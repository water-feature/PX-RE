/*
 * Prophet X — OLED Sample Waveform Display (QNX side, v2.1)
 *
 * Implements:
 *   - Full max-abs WAV peak extraction (16-bit PCM, 24-bit PCM, 32-bit float,
 *     WAVE_FORMAT_EXTENSIBLE, mono/stereo, bounded chunk walk, lseek+read only,
 *     strict short-read error handling).
 *   - Exponential column mapping matching ApplySampleEndpointExpMap (0x118e60)
 *     so waveform columns align pixel-for-pixel with PIC Start/End/Center/Window.
 *   - 512-entry real LRU cache keyed by 64-bit path hash + file size.
 *   - Wait-free 3-slot triple buffers (single-owner handoff, zero data races)
 *     between wf_on_note -> worker -> wf_pump, with per-slot request generation.
 *   - Sender-only deduplication (eliminates A-B-A, A-then-fail, and handler-reuse bugs).
 *   - Checked PCIe ring-buffer transmission with 256-word headroom reservation
 *     and congestion deferral (never advances or marks sent on queue full).
 */

#include <stdint.h>
#include <stddef.h>

#ifdef WF_TARGET_QNX
typedef long off_t;
typedef long ssize_t;
typedef uint32_t pthread_t;
#define O_RDONLY 0
#define SEEK_SET 0
#define SEEK_END 2

extern int       open(const char *path, int oflag, ...);
extern off_t     lseek(int fd, off_t offset, int whence);
extern ssize_t   read(int fd, void *buf, size_t nbyte);
extern int       close(int fd);
extern int       usleep(unsigned int usec);
extern int       pthread_create(pthread_t *thread, const void *attr, void *(*start)(void *), void *arg);
extern pthread_t pthread_self(void);
extern int       pthread_setschedprio(pthread_t thread, int prio);
extern void     *memcpy(void *dst, const void *src, size_t n);
extern void     *memset(void *dst, int c, size_t n);
extern double    pow(double x, double y);
extern uint64_t  px_gettime_ms(void) __attribute__((visibility("hidden")));
#else
#include <string.h>
#include <math.h>
#include <fcntl.h>
#include <unistd.h>
#include <pthread.h>
#endif

#define WF_NUM_INST                2
#define WF_NUM_LAYER               2
#define WF_NUM_SLOTS               (WF_NUM_INST * WF_NUM_LAYER)

#define WF_COLS                    246
#define WF_CHUNKS                  62
#define WF_MAX_HALF_H              14
#define WF_PATH_MAX                256
#define WF_CACHE_SLOTS             512
#define WF_READ_BUF_BYTES          65536

/* Wire protocol (tag 0x51) */
#define WF_TAG_OP_BASE             0x5100u
#define WF_SUB_BEGIN               0x80u
#define WF_SUB_END                 0x81u
#define WF_SUB_CLEAR               0x82u
#define WF_FRAME_WORDS             (1 + WF_CHUNKS + 1) /* BEGIN + 62 DATA + END = 64 */

/* Mapping modes */
#define WF_MAP_EXP                 0
#define WF_MAP_LINEAR              1

/* Default pacing, rate-limit, and PCIe ring headroom */
#define WF_DEFAULT_WORDS_PER_CYCLE 16u
#define WF_DEFAULT_MIN_INTERVAL_MS 100u
#define WF_RING_CAPACITY           4096u
#define WF_RING_RESERVE            256u  /* leave >= 256 words for stock meters/control */

/* Exact constants from Prophet X QNX ELF (.rodata 0x15ec0c, 0x15ec10) */
#define PX_EXP_BASE                1.0049999952316284
#define PX_EXP_SCALE               0.006903898436576128

typedef void (*send_pic_fn)(void *ctx, uint32_t opcode, uint32_t data16);
typedef int  (*try_send_pic_fn)(void *ctx, uint32_t opcode, uint32_t data16);

/* ---- Little-endian & utility helpers ---- */
static int wf_memeq(const void *a, const void *b, size_t n) {
    const uint8_t *pa = (const uint8_t *)a;
    const uint8_t *pb = (const uint8_t *)b;
    for (size_t i = 0; i < n; i++) {
        if (pa[i] != pb[i]) return 0;
    }
    return 1;
}

static uint16_t rd_u16_le(const uint8_t *p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t rd_u32_le(const uint8_t *p) {
    return (uint32_t)p[0]
         | ((uint32_t)p[1] << 8)
         | ((uint32_t)p[2] << 16)
         | ((uint32_t)p[3] << 24);
}

static int32_t rd_s24_le(const uint8_t *p) {
    uint32_t u = (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16);
    if (u & 0x800000u) u |= 0xFF000000u;
    return (int32_t)u;
}

static float rd_f32_le(const uint8_t *p) {
    uint32_t u = rd_u32_le(p);
    float f;
    memcpy(&f, &u, sizeof(f));
    return f;
}

static ssize_t read_at(int fd, void *buf, size_t len, off_t off) {
    if (lseek(fd, off, SEEK_SET) != off) return -1;
    uint8_t *dst = (uint8_t *)buf;
    size_t done = 0;
    while (done < len) {
        ssize_t n = read(fd, dst + done, len - done);
        if (n < 0) return -1;
        if (n == 0) break;
        done += (size_t)n;
    }
    return (ssize_t)done;
}

static uint64_t fnv1a_64(const char *s) {
    uint64_t h = 14695981039346656037ULL;
    while (*s) {
        h ^= (uint8_t)*s++;
        h *= 1099511628211ULL;
    }
    return h;
}

static double px_exp_frac(double p) {
    if (p <= 0.0) return 0.0;
    if (p >= 999.0) return 1.0;
    double v = (pow(PX_EXP_BASE, p) - 1.0) * PX_EXP_SCALE;
    if (v < 0.0) v = 0.0;
    if (v > 1.0) v = 1.0;
    return v;
}

static uint8_t wf_calc_csum(const uint16_t chunks[WF_CHUNKS]) {
    uint8_t x = 0;
    for (uint32_t i = 0; i < WF_CHUNKS; i++) {
        x ^= (uint8_t)(chunks[i] >> 8);
        x ^= (uint8_t)(chunks[i] & 0xFFu);
    }
    return x;
}

/*
 * Compute 62 packed 4x4-bit peak chunks (246 columns, 0..14 half-height).
 * Returns 0 on full success, <0 on any format or I/O error (never returns
 * partial/truncated peaks).
 */
int wf_compute_from_wav_ex(const char *path, uint16_t out_chunks[WF_CHUNKS], int map_mode) {
    if (!path || !path[0] || !out_chunks) return -1;

    int fd = open(path, O_RDONLY);
    if (fd < 0) return -1;

    off_t file_size = lseek(fd, 0, SEEK_END);
    if (file_size < 44) {
        close(fd);
        return -2;
    }

    uint8_t hdr[12];
    if (read_at(fd, hdr, 12, 0) != 12 ||
        !wf_memeq(hdr, "RIFF", 4) ||
        !wf_memeq(hdr + 8, "WAVE", 4)) {
        close(fd);
        return -2;
    }

    uint16_t fmt_tag = 0, channels = 0, bits = 0;
    int have_fmt = 0;
    off_t data_off = 0;
    uint64_t data_size = 0;
    off_t pos = 12;

    for (int iter = 0; iter < 64 && pos + 8 <= file_size; iter++) {
        uint8_t ch[8];
        if (read_at(fd, ch, 8, pos) != 8) break;
        uint32_t csz = rd_u32_le(ch + 4);
        off_t body = pos + 8;
        if (body > file_size) break;

        if (wf_memeq(ch, "fmt ", 4) && csz >= 16 && body + 16 <= file_size) {
            uint8_t fmt[40];
            size_t to_rd = csz < sizeof(fmt) ? (size_t)csz : sizeof(fmt);
            if (body + (off_t)to_rd > file_size) to_rd = (size_t)(file_size - body);
            if (read_at(fd, fmt, to_rd, body) != (ssize_t)to_rd) break;
            fmt_tag  = rd_u16_le(fmt + 0);
            channels = rd_u16_le(fmt + 2);
            bits     = rd_u16_le(fmt + 14);
            if (fmt_tag == 0xFFFEu && to_rd >= 40) {
                fmt_tag = rd_u16_le(fmt + 24);
            }
            have_fmt = 1;
        } else if (wf_memeq(ch, "data", 4)) {
            data_off = body;
            uint64_t avail = (uint64_t)(file_size - body);
            data_size = (uint64_t)csz <= avail ? (uint64_t)csz : avail;
            if (have_fmt) break;
        }

        off_t next = body + (off_t)csz + (csz & 1u);
        if (next <= pos) break;
        pos = next;
    }

    int is_pcm16 = (fmt_tag == 1 && bits == 16);
    int is_pcm24 = (fmt_tag == 1 && bits == 24);
    int is_flt32 = (fmt_tag == 3 && bits == 32);

    if (!have_fmt || data_off == 0 || data_size == 0 ||
        (channels != 1 && channels != 2) ||
        (!is_pcm16 && !is_pcm24 && !is_flt32)) {
        close(fd);
        return -3;
    }

    uint32_t sample_bytes = (uint32_t)(bits / 8);
    uint32_t frame_bytes  = (uint32_t)channels * sample_bytes;
    uint64_t total_frames = data_size / frame_bytes;
    if (total_frames == 0) {
        close(fd);
        return -4;
    }

    uint64_t col_start[WF_COLS];
    uint64_t col_end[WF_COLS];
    for (uint32_t c = 0; c < WF_COLS; c++) {
        uint64_t s, e;
        if (map_mode == WF_MAP_LINEAR) {
            s = (c * total_frames) / WF_COLS;
            e = ((c + 1) * total_frames) / WF_COLS;
        } else {
            double p0 = ((double)c * 999.0) / (double)WF_COLS;
            double p1 = ((double)(c + 1) * 999.0) / (double)WF_COLS;
            s = (uint64_t)(px_exp_frac(p0) * (double)total_frames);
            e = (uint64_t)(px_exp_frac(p1) * (double)total_frames);
        }
        if (s >= total_frames) s = total_frames - 1;
        if (e > total_frames)  e = total_frames;
        if (e <= s)            e = s + 1;
        col_start[c] = s;
        col_end[c]   = e;
    }

    static uint8_t io_buf[WF_READ_BUF_BYTES];
    float raw_peaks[WF_COLS];
    memset(raw_peaks, 0, sizeof(raw_peaks));
    float global_max = 0.0f;

    uint32_t frames_per_buf = WF_READ_BUF_BYTES / frame_bytes;
    if (frames_per_buf == 0) frames_per_buf = 1;
    uint32_t col_first = 0;

    if (lseek(fd, data_off, SEEK_SET) != data_off) {
        close(fd);
        return -5;
    }

    uint64_t frame_idx = 0;
    while (frame_idx < total_frames) {
        uint64_t rem = total_frames - frame_idx;
        uint32_t want = rem < (uint64_t)frames_per_buf ? (uint32_t)rem : frames_per_buf;
        size_t want_bytes = (size_t)want * frame_bytes;
        size_t got_total = 0;
        while (got_total < want_bytes) {
            ssize_t got = read(fd, io_buf + got_total, want_bytes - got_total);
            if (got <= 0) {
                close(fd);
                return -6; /* strict: never cache or display partial/corrupt peaks */
            }
            got_total += (size_t)got;
        }

        for (uint32_t f = 0; f < want; f++, frame_idx++) {
            const uint8_t *fp = io_buf + (size_t)f * frame_bytes;
            float mag = 0.0f;
            for (uint16_t ch_i = 0; ch_i < channels; ch_i++) {
                const uint8_t *sp = fp + (size_t)ch_i * sample_bytes;
                float a = 0.0f;
                if (is_pcm16) {
                    int16_t s16 = (int16_t)rd_u16_le(sp);
                    int32_t v = s16 < 0 ? -(int32_t)s16 : (int32_t)s16;
                    a = (float)v / 32768.0f;
                } else if (is_pcm24) {
                    int32_t s24 = rd_s24_le(sp);
                    int32_t v = s24 < 0 ? -s24 : s24;
                    a = (float)v / 8388608.0f;
                } else {
                    float fl = rd_f32_le(sp);
                    if (fl != fl) fl = 0.0f;
                    a = fl < 0.0f ? -fl : fl;
                    if (a > 1e6f) a = 1e6f;
                }
                if (a > mag) mag = a;
            }

            while (col_first < WF_COLS && col_end[col_first] <= frame_idx) {
                col_first++;
            }
            for (uint32_t c = col_first; c < WF_COLS && col_start[c] <= frame_idx; c++) {
                if (mag > raw_peaks[c]) {
                    raw_peaks[c] = mag;
                    if (mag > global_max) global_max = mag;
                }
            }
        }
    }
    close(fd);

    uint8_t heights[248];
    memset(heights, 0, sizeof(heights));
    if (global_max > 0.0f) {
        for (uint32_t c = 0; c < WF_COLS; c++) {
            float scaled = (raw_peaks[c] / global_max) * (float)WF_MAX_HALF_H + 0.5f;
            int32_t h = (int32_t)scaled;
            if (h < 0) h = 0;
            if (h > WF_MAX_HALF_H) h = WF_MAX_HALF_H;
            heights[c] = (uint8_t)h;
        }
    }

    for (uint32_t c = 0; c < WF_CHUNKS; c++) {
        out_chunks[c] = (uint16_t)(
            ((uint16_t)(heights[c * 4 + 0] & 0xFu) << 12) |
            ((uint16_t)(heights[c * 4 + 1] & 0xFu) << 8)  |
            ((uint16_t)(heights[c * 4 + 2] & 0xFu) << 4)  |
            ((uint16_t)(heights[c * 4 + 3] & 0xFu))
        );
    }
    return 0;
}

int wf_compute_from_wav(const char *path, uint16_t out_chunks[WF_CHUNKS]) {
    return wf_compute_from_wav_ex(path, out_chunks, WF_MAP_EXP);
}

/* ---- 512-entry real LRU cache (worker-thread-only) ---- */
typedef struct {
    uint64_t path_hash;
    uint64_t file_size;
    uint64_t last_used;
    uint16_t chunks[WF_CHUNKS];
    uint8_t  valid;
} wf_cache_entry_t;

static wf_cache_entry_t g_cache[WF_CACHE_SLOTS];
static uint64_t         g_lru_clock = 0;

static int wf_cache_lookup(uint64_t h, uint64_t fsz, uint16_t out[WF_CHUNKS]) {
    for (uint32_t i = 0; i < WF_CACHE_SLOTS; i++) {
        if (g_cache[i].valid &&
            g_cache[i].path_hash == h &&
            g_cache[i].file_size == fsz) {
            g_cache[i].last_used = ++g_lru_clock;
            memcpy(out, g_cache[i].chunks, sizeof(g_cache[i].chunks));
            return 1;
        }
    }
    return 0;
}

static void wf_cache_insert(uint64_t h, uint64_t fsz, const uint16_t chunks[WF_CHUNKS]) {
    uint32_t victim = 0;
    uint64_t oldest = UINT64_MAX;
    for (uint32_t i = 0; i < WF_CACHE_SLOTS; i++) {
        if (!g_cache[i].valid) {
            victim = i;
            break;
        }
        if (g_cache[i].path_hash == h && g_cache[i].file_size == fsz) {
            victim = i;
            break;
        }
        if (g_cache[i].last_used < oldest) {
            oldest = g_cache[i].last_used;
            victim = i;
        }
    }
    g_cache[victim].path_hash = h;
    g_cache[victim].file_size = fsz;
    g_cache[victim].last_used = ++g_lru_clock;
    memcpy(g_cache[victim].chunks, chunks, sizeof(g_cache[victim].chunks));
    g_cache[victim].valid = 1;
}

/* ---- Wait-free 3-slot triple-buffered handoffs (strict single-owner buffers) ----
 *
 * Invariant: at all times {write_idx, pub & 3, read_idx} is a permutation of {0,1,2}.
 * Note: to keep all globals zero-initialized (.bss), we encode slot indices with
 * an offset or initialize lazily on first use:
 *   raw_idx = 0 -> slot 0, 1 -> slot 1, 2 -> slot 2.
 *   We use a 1-bit `inited`? Even simpler:
 *     write_idx starts at 0, pub starts at 1 (via XOR 1 on pub!), read_idx starts at 2 (via XOR 2)!
 *   Let's check:
 *     Initially (all zero in .bss):
 *       w_raw = 0  -> idx 0
 *       p_raw = 0  -> (p_raw ^ 1) = idx 1, dirty = 0
 *       r_raw = 0  -> (r_raw ^ 2) = idx 2
 *     Perfect permutation {0, 1, 2} from all-zero .bss with ZERO init function needed!
 */
#define TB_DIRTY_BIT 4u

typedef struct {
    uint32_t req_gen;
    uint8_t  is_clear;
    char     path[WF_PATH_MAX];
} wf_req_t;

typedef struct {
    uint32_t req_gen;
    uint8_t  is_clear;
    uint64_t path_hash;
    uint64_t file_size;
    uint16_t chunks[WF_CHUNKS];
} wf_res_t;

typedef struct {
    wf_req_t buf[3];
    uint32_t write_idx;       /* producer-only: starts 0 */
    uint32_t pub_x1;          /* atomic: stores (idx | dirty) ^ 1; starts 0 => idx=1, dirty=0 */
    uint32_t read_idx_x2;     /* consumer-only: stores idx ^ 2; starts 0 => idx=2 */
    uint32_t next_req_gen;    /* producer-only monotonic counter */
} wf_req_pipe_t;

typedef struct {
    wf_res_t buf[3];
    uint32_t write_idx;       /* worker-only: starts 0 */
    uint32_t pub_x1;          /* atomic: stores (idx | dirty) ^ 1; starts 0 => idx=1, dirty=0 */
    uint32_t read_idx_x2;     /* sender-only: stores idx ^ 2; starts 0 => idx=2 */
} wf_res_pipe_t;

typedef struct {
    uint8_t  has_pending;     /* sender-only: res_buf[read_idx] holds un-transmitted result */
    uint8_t  last_valid;      /* sender-only: have we delivered at least one state for this slot? */
    uint8_t  last_is_clear;   /* sender-only: was last delivered state CLEAR? */
    uint64_t last_hash;       /* sender-only */
    uint64_t last_size;       /* sender-only */
    uint64_t last_send_ms;    /* sender-only */
} wf_sender_slot_t;

typedef struct {
    uint8_t  active;
    uint8_t  slot;
    uint8_t  seq;
    uint8_t  pos;             /* 0..64 (or 0..1 for CLEAR) */
    uint8_t  count;           /* 64 for waveform, 1 for CLEAR */
    uint8_t  is_clear;
    uint32_t req_gen;
    uint64_t path_hash;
    uint64_t file_size;
    uint16_t op[WF_FRAME_WORDS];
    uint16_t data[WF_FRAME_WORDS];
} wf_inflight_t;

static wf_req_pipe_t    g_req_pipe[WF_NUM_SLOTS];
static wf_res_pipe_t    g_res_pipe[WF_NUM_SLOTS];
static wf_sender_slot_t g_sender[WF_NUM_SLOTS];
static wf_inflight_t    g_inflight;
static uint8_t          g_tx_seq = 0;
static uint32_t         g_rr_slot = 0;
static uint32_t         g_words_per_cycle = 0; /* 0 => WF_DEFAULT_WORDS_PER_CYCLE */
static uint32_t         g_min_interval_ms = 0; /* 0 unless g_min_interval_set != 0 */
static uint8_t          g_min_interval_set = 0;
static int              g_map_mode = WF_MAP_EXP;

void wf_reset_state(void) {
    memset(g_cache, 0, sizeof(g_cache));
    g_lru_clock = 0;
    memset(g_req_pipe, 0, sizeof(g_req_pipe));
    memset(g_res_pipe, 0, sizeof(g_res_pipe));
    memset(g_sender, 0, sizeof(g_sender));
    memset(&g_inflight, 0, sizeof(g_inflight));
    g_tx_seq = 0;
    g_rr_slot = 0;
    g_words_per_cycle = 0;
    g_min_interval_ms = 0;
    g_min_interval_set = 0;
    g_map_mode = WF_MAP_EXP;
}

void wf_config(uint32_t words_per_cycle, uint32_t min_interval_ms, int map_mode) {
    if (words_per_cycle >= 1 && words_per_cycle <= WF_FRAME_WORDS)
        g_words_per_cycle = words_per_cycle;
    g_min_interval_ms = min_interval_ms;
    g_min_interval_set = 1;
    g_map_mode = (map_mode == WF_MAP_LINEAR) ? WF_MAP_LINEAR : WF_MAP_EXP;
}

/* Publish a request (waveform path or clear) into slot's triple buffer. */
static void wf_req_publish(uint32_t slot, uint8_t is_clear, const char *path) {
    wf_req_pipe_t *p = &g_req_pipe[slot];
    uint32_t w = p->write_idx & 3u;
    wf_req_t *dst = &p->buf[w];

    dst->req_gen = ++p->next_req_gen;
    dst->is_clear = is_clear;
    if (!is_clear && path && path[0]) {
        size_t i = 0;
        for (; i < WF_PATH_MAX - 1 && path[i] != '\0'; i++) {
            dst->path[i] = path[i];
        }
        dst->path[i] = '\0';
    } else {
        dst->path[0] = '\0';
    }

    uint32_t old = __atomic_exchange_n(&p->pub_x1, (w | TB_DIRTY_BIT) ^ 1u, __ATOMIC_ACQ_REL) ^ 1u;
    p->write_idx = old & 3u;
}

/*
 * Called from NoteOn hook (0x23b2d in HandleMessage, get_messages thread).
 * Never skips on raw pointer identity (handles reused CWavHandler* safely).
 */
void wf_on_note(uint32_t inst, uint32_t layer, const void *wav_handler, const char *path) {
    if (inst >= WF_NUM_INST || layer >= WF_NUM_LAYER) return;
    uint32_t slot = layer * WF_NUM_INST + inst;
    if (!wav_handler || !path || !path[0]) {
        wf_req_publish(slot, 1u, NULL);
    } else {
        wf_req_publish(slot, 0u, path);
    }
}

void wf_clear_slot(uint32_t inst, uint32_t layer) {
    if (inst >= WF_NUM_INST || layer >= WF_NUM_LAYER) return;
    uint32_t slot = layer * WF_NUM_INST + inst;
    wf_req_publish(slot, 1u, NULL);
}

/* Claim latest request if dirty. Returns pointer to exclusively-owned buffer or NULL. */
static const wf_req_t *wf_req_claim(uint32_t slot) {
    wf_req_pipe_t *p = &g_req_pipe[slot];
    uint32_t cur = __atomic_load_n(&p->pub_x1, __ATOMIC_RELAXED) ^ 1u;
    if (!(cur & TB_DIRTY_BIT)) return NULL;
    uint32_t r = p->read_idx_x2 ^ 2u;
    uint32_t old = __atomic_exchange_n(&p->pub_x1, r ^ 1u, __ATOMIC_ACQ_REL) ^ 1u;
    if (!(old & TB_DIRTY_BIT)) return NULL;
    uint32_t nr = old & 3u;
    p->read_idx_x2 = nr ^ 2u;
    return &p->buf[nr];
}

/* Publish a computed result (or clear) from worker -> sender via triple buffer. */
static void wf_res_publish(uint32_t slot, uint32_t req_gen, uint8_t is_clear,
                           uint64_t path_hash, uint64_t file_size,
                           const uint16_t chunks[WF_CHUNKS]) {
    wf_res_pipe_t *p = &g_res_pipe[slot];
    uint32_t w = p->write_idx & 3u;
    wf_res_t *dst = &p->buf[w];

    dst->req_gen   = req_gen;
    dst->is_clear  = is_clear;
    dst->path_hash = path_hash;
    dst->file_size = file_size;
    if (!is_clear && chunks) {
        memcpy(dst->chunks, chunks, sizeof(dst->chunks));
    }

    uint32_t old = __atomic_exchange_n(&p->pub_x1, (w | TB_DIRTY_BIT) ^ 1u, __ATOMIC_ACQ_REL) ^ 1u;
    p->write_idx = old & 3u;
}

/* Claim latest result if dirty (sender-only). Returns 1 if claimed new buffer. */
static int wf_res_claim(uint32_t slot) {
    wf_res_pipe_t *p = &g_res_pipe[slot];
    uint32_t cur = __atomic_load_n(&p->pub_x1, __ATOMIC_RELAXED) ^ 1u;
    if (!(cur & TB_DIRTY_BIT)) return 0;
    uint32_t r = p->read_idx_x2 ^ 2u;
    uint32_t old = __atomic_exchange_n(&p->pub_x1, r ^ 1u, __ATOMIC_ACQ_REL) ^ 1u;
    if (!(old & TB_DIRTY_BIT)) return 0;
    p->read_idx_x2 = (old & 3u) ^ 2u;
    return 1;
}

static const wf_res_t *wf_res_current(uint32_t slot) {
    wf_res_pipe_t *p = &g_res_pipe[slot];
    return &p->buf[p->read_idx_x2 ^ 2u];
}

/*
 * Worker step: processes every slot that has a new request.
 * Never reads or writes sender-owned last_sent_* state.
 */
int wf_worker_step(void) {
    int processed = 0;
    uint16_t chunks[WF_CHUNKS];

    for (uint32_t slot = 0; slot < WF_NUM_SLOTS; slot++) {
        const wf_req_t *req = wf_req_claim(slot);
        if (!req) continue;

        if (req->is_clear || !req->path[0]) {
            wf_res_publish(slot, req->req_gen, 1u, 0, 0, NULL);
            processed++;
            continue;
        }

        int fd = open(req->path, O_RDONLY);
        if (fd < 0) {
            wf_res_publish(slot, req->req_gen, 1u, 0, 0, NULL);
            processed++;
            continue;
        }
        off_t sz = lseek(fd, 0, SEEK_END);
        close(fd);
        if (sz < 44) {
            wf_res_publish(slot, req->req_gen, 1u, 0, 0, NULL);
            processed++;
            continue;
        }

        uint64_t h   = fnv1a_64(req->path);
        uint64_t fsz = (uint64_t)sz;
        int hit = wf_cache_lookup(h, fsz, chunks);
        if (!hit) {
            if (wf_compute_from_wav_ex(req->path, chunks, g_map_mode) != 0) {
                wf_res_publish(slot, req->req_gen, 1u, 0, 0, NULL);
                processed++;
                continue;
            }
            wf_cache_insert(h, fsz, chunks);
        }

        wf_res_publish(slot, req->req_gen, 0u, h, fsz, chunks);
        processed++;
    }
    return processed;
}

/*
 * Checked paced transmitter (sender-thread-only).
 * try_send_fn returns 0 on success, non-zero on congestion (queue full).
 * On congestion, defers without advancing pos or marking sent.
 */
int wf_pump_checked(void *audio_loop, try_send_pic_fn try_send_fn, uint64_t now_ms) {
    if (!try_send_fn) return 0;

    /* Absorb any newly published results into sender's owned read buffers */
    for (uint32_t s = 0; s < WF_NUM_SLOTS; s++) {
        if (wf_res_claim(s)) {
            g_sender[s].has_pending = 1u;
        }
    }

    if (!g_inflight.active) {
        uint32_t min_iv = g_min_interval_set ? g_min_interval_ms : WF_DEFAULT_MIN_INTERVAL_MS;
        for (uint32_t k = 0; k < WF_NUM_SLOTS; k++) {
            uint32_t slot = (g_rr_slot + k) % WF_NUM_SLOTS;
            wf_sender_slot_t *ss = &g_sender[slot];
            if (!ss->has_pending) continue;

            const wf_res_t *res = wf_res_current(slot);

            /* Sender-only dedup: only skip if desired state already matches delivered state */
            if (res->is_clear) {
                if (ss->last_valid && ss->last_is_clear) {
                    ss->has_pending = 0u;
                    continue;
                }
                g_inflight.active    = 1u;
                g_inflight.slot      = (uint8_t)slot;
                g_inflight.pos       = 0u;
                g_inflight.count     = 1u;
                g_inflight.is_clear  = 1u;
                g_inflight.req_gen   = res->req_gen;
                g_inflight.path_hash = 0;
                g_inflight.file_size = 0;
                g_inflight.op[0]     = (uint16_t)(WF_TAG_OP_BASE | WF_SUB_CLEAR);
                g_inflight.data[0]   = (uint16_t)(slot & 0xFu);
                ss->has_pending      = 0u;
                g_rr_slot = (slot + 1u) % WF_NUM_SLOTS;
                break;
            }

            if (ss->last_valid && !ss->last_is_clear &&
                ss->last_hash == res->path_hash && ss->last_size == res->file_size) {
                ss->has_pending = 0u;
                continue;
            }

            if (ss->last_send_ms != 0 && now_ms < ss->last_send_ms + (uint64_t)min_iv) {
                continue;
            }

            uint8_t seq  = ++g_tx_seq;
            uint8_t csum = wf_calc_csum(res->chunks);

            g_inflight.active    = 1u;
            g_inflight.slot      = (uint8_t)slot;
            g_inflight.seq       = seq;
            g_inflight.pos       = 0u;
            g_inflight.count     = WF_FRAME_WORDS;
            g_inflight.is_clear  = 0u;
            g_inflight.req_gen   = res->req_gen;
            g_inflight.path_hash = res->path_hash;
            g_inflight.file_size = res->file_size;

            g_inflight.op[0]   = (uint16_t)(WF_TAG_OP_BASE | WF_SUB_BEGIN);
            g_inflight.data[0] = (uint16_t)(((uint16_t)seq << 8) | (slot & 0xFu));
            for (uint32_t c = 0; c < WF_CHUNKS; c++) {
                g_inflight.op[1 + c]   = (uint16_t)(WF_TAG_OP_BASE | c);
                g_inflight.data[1 + c] = res->chunks[c];
            }
            g_inflight.op[1 + WF_CHUNKS]   = (uint16_t)(WF_TAG_OP_BASE | WF_SUB_END);
            g_inflight.data[1 + WF_CHUNKS] = (uint16_t)(((uint16_t)seq << 8) | csum);

            ss->has_pending = 0u;
            g_rr_slot = (slot + 1u) % WF_NUM_SLOTS;
            break;
        }
    }

    if (!g_inflight.active) return 0;

    int sent = 0;
    uint32_t budget = g_words_per_cycle ? g_words_per_cycle : WF_DEFAULT_WORDS_PER_CYCLE;
    while (g_inflight.pos < g_inflight.count && budget > 0) {
        uint8_t p = g_inflight.pos;
        /* Before committing END, recheck if a truly different result superseded this frame */
        if (!g_inflight.is_clear && p == WF_FRAME_WORDS - 1u) {
            uint32_t sl = g_inflight.slot;
            if (wf_res_claim(sl)) {
                g_sender[sl].has_pending = 1u;
            }
            if (g_sender[sl].has_pending) {
                const wf_res_t *nr = wf_res_current(sl);
                if (nr->req_gen != g_inflight.req_gen) {
                    if (!nr->is_clear &&
                        nr->path_hash == g_inflight.path_hash &&
                        nr->file_size == g_inflight.file_size) {
                        /* Identical sample re-published with newer gen: absorb and finish END */
                        g_sender[sl].has_pending = 0u;
                        g_inflight.req_gen = nr->req_gen;
                    } else {
                        /* Different waveform or CLEAR superseded this frame: abort before END */
                        g_inflight.active = 0u;
                        return sent;
                    }
                }
            }
        }
        if (try_send_fn(audio_loop, g_inflight.op[p], g_inflight.data[p]) != 0) {
            /* Congestion: defer without advancing pos or marking sent */
            break;
        }
        g_inflight.pos = (uint8_t)(p + 1u);
        sent++;
        budget--;
    }

    if (g_inflight.pos >= g_inflight.count) {
        wf_sender_slot_t *ss = &g_sender[g_inflight.slot];
        ss->last_valid    = 1u;
        ss->last_is_clear = g_inflight.is_clear;
        ss->last_hash     = g_inflight.path_hash;
        ss->last_size     = g_inflight.file_size;
        if (!g_inflight.is_clear) {
            ss->last_send_ms = now_ms;
        }
        g_inflight.active = 0u;
    }

    return sent;
}

/* Host-compatible wrapper (always-succeeding callback) */
typedef struct {
    void       *ctx;
    send_pic_fn fn;
} wf_unchecked_wrap_t;

static int wf_unchecked_adapter(void *wctx, uint32_t op, uint32_t d16) {
    wf_unchecked_wrap_t *w = (wf_unchecked_wrap_t *)wctx;
    w->fn(w->ctx, op, d16);
    return 0;
}

int wf_pump(void *audio_loop, send_pic_fn send_fn, uint64_t now_ms) {
    if (!send_fn) return 0;
    wf_unchecked_wrap_t w = { audio_loop, send_fn };
    return wf_pump_checked(&w, wf_unchecked_adapter, now_ms);
}

#ifdef WF_TARGET_QNX
static volatile uint32_t g_worker_started = 0;
static volatile uint32_t g_pump_busy      = 0;
static volatile uint32_t g_push_lock      = 0;

static void *wf_worker_thread(void *arg) {
    (void)arg;
    /* Explicit low priority (10 = normal QNX user thread, far below get_messages=245 & audio) */
    (void)pthread_setschedprio(pthread_self(), 10);
    for (;;) {
        wf_worker_step();
        usleep(10000u); /* 10 ms polling cadence */
    }
    return NULL;
}

/*
 * Serialized replacement for CPCIeMessages::PushMessage (hooked at 0x44f10).
 * Protects ALL writers (HandleMessage, PreLPF meters, LibraryCopy, and wf_pump_tick)
 * against concurrent slot selection / write-index rollback.
 */
uint64_t wf_push_locked(void *pcie_msgs, const uint32_t *word) {
    if (!pcie_msgs || !word) return 1;
    void *dma = *(void **)((char *)pcie_msgs + 8);
    if (!dma) return 1;

    uint32_t w = *word;
    if ((w >> 24) == 0x50u) {
        /* Priority-250 audio worker meter: non-blocking trylock so it can NEVER
         * spin-deadlock if it preempts prio-245 HandleMessage on the same CPU. */
        if (__atomic_exchange_n(&g_push_lock, 1u, __ATOMIC_ACQUIRE) != 0u) {
            return 4;
        }
    } else {
        /* Control messages (0x40xx/0x60xx): reliable delivery; prio-245 cannot
         * preempt a prio-250 lock holder on the same CPU. */
        while (__atomic_exchange_n(&g_push_lock, 1u, __ATOMIC_ACQUIRE) != 0u) {
            __asm__ volatile("pause");
        }
    }

    uint32_t wr   = *(volatile uint32_t *)((char *)dma + 0xc014);
    uint32_t next = wr + 1u;
    if (next == WF_RING_CAPACITY) next = 0u;
    uint32_t rd   = *(volatile uint32_t *)((char *)dma + 0xc010);

    uint64_t rc = 4; /* full */
    if (next != rd) {
        *(volatile uint32_t *)((char *)dma + 0x8000 + (size_t)wr * 4u) = w;
        __atomic_thread_fence(__ATOMIC_RELEASE);
        *(volatile uint32_t *)((char *)dma + 0xc014) = next;
        rc = 0;
    }

    __atomic_store_n(&g_push_lock, 0u, __ATOMIC_RELEASE);
    return rc;
}

/*
 * Checked waveform push under the same g_push_lock as wf_push_locked.
 * Uses non-blocking trylock (never spins on the audio thread) and atomically
 * enforces >= 256 free-slot headroom for stock control/meter traffic.
 */
static int wf_qnx_try_send(void *audio_loop, uint32_t opcode, uint32_t data16) {
    if (!audio_loop) return 1;
    void *pcie_msgs = *(void **)((char *)audio_loop + 0x1ff0);
    if (!pcie_msgs) return 1;
    void *dma = *(void **)((char *)pcie_msgs + 8);
    if (!dma) return 1;

    if (__atomic_exchange_n(&g_push_lock, 1u, __ATOMIC_ACQUIRE) != 0u) {
        return 4; /* stock writer active: defer without spinning */
    }

    uint32_t rd = *(volatile uint32_t *)((char *)dma + 0xc010);
    uint32_t wr = *(volatile uint32_t *)((char *)dma + 0xc014);
    uint32_t used = (wr - rd) & (WF_RING_CAPACITY - 1u);
    uint32_t free_slots = (WF_RING_CAPACITY - 1u) - used;

    int rc = 4;
    if (free_slots > WF_RING_RESERVE) {
        uint32_t next = wr + 1u;
        if (next == WF_RING_CAPACITY) next = 0u;
        if (next != rd) {
            uint32_t word = (opcode << 16) | (data16 & 0xFFFFu);
            *(volatile uint32_t *)((char *)dma + 0x8000 + (size_t)wr * 4u) = word;
            __atomic_thread_fence(__ATOMIC_RELEASE);
            *(volatile uint32_t *)((char *)dma + 0xc014) = next;
            rc = 0;
        }
    }

    __atomic_store_n(&g_push_lock, 0u, __ATOMIC_RELEASE);
    return rc;
}

/* Lazy worker launch from HandleMessage (get_messages thread), retries on failure. */
void wf_on_note_entry(uint32_t inst, uint32_t layer, const void *wav_handler) {
    if (__atomic_load_n(&g_worker_started, __ATOMIC_ACQUIRE) != 2u) {
        if (__atomic_exchange_n(&g_worker_started, 1u, __ATOMIC_ACQ_REL) == 0u) {
            pthread_t tid;
            if (pthread_create(&tid, NULL, wf_worker_thread, NULL) == 0) {
                __atomic_store_n(&g_worker_started, 2u, __ATOMIC_RELEASE);
            } else {
                __atomic_store_n(&g_worker_started, 0u, __ATOMIC_RELEASE); /* retry on next note */
            }
        }
    }
    wf_on_note(inst, layer, wav_handler, (const char *)wav_handler);
}

/*
 * Unconditional per-block pump called from PreLPFProcessLoop @ 0x19be6.
 * Fast-path idle check avoids gettime_ms() when nothing is pending or in-flight.
 */
void wf_pump_tick(void *audio_loop) {
    if (!audio_loop) return;
    if (__atomic_exchange_n(&g_pump_busy, 1u, __ATOMIC_ACQUIRE) != 0u) return;

    int any_work = g_inflight.active;
    if (!any_work) {
        for (uint32_t s = 0; s < WF_NUM_SLOTS; s++) {
            uint32_t cur = __atomic_load_n(&g_res_pipe[s].pub_x1, __ATOMIC_RELAXED) ^ 1u;
            if ((cur & TB_DIRTY_BIT) || g_sender[s].has_pending) {
                any_work = 1;
                break;
            }
        }
    }

    if (any_work) {
        uint64_t now_ms = px_gettime_ms();
        wf_pump_checked(audio_loop, wf_qnx_try_send, now_ms);
    }

    __atomic_store_n(&g_pump_busy, 0u, __ATOMIC_RELEASE);
}
#endif
