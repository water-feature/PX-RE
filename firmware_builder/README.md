# Build the combined update

Run from the repository root with Python 3.11 or newer and Clang on your PATH. The verified build used Python 3.13.7 and Apple Clang 17.0.0 (clang-1700.0.13.5) on macOS. Compiler differences may change the output. The builder rejects any result that differs from the pinned release.

```sh
python3 firmware_builder/patch.py /path/to/PxUpdate_V2.2.2.0.0.bin -o /path/to/PxUpdate_V2.2.2.2.9.bin
```

Use a new output path. The builder saves the update and a JSON report alongside it. Verify the [size and hash](../ARCHITECTURE.md#exact-package-layout) before use. Keep the generated files private.

## Directory map

- [build.py](direct/build.py) checks the input, assembles the components and verifies the final container.
- [qnx.py](direct/qnx.py) and [pic.py](direct/pic.py) generate the application and controller changes.
- [release.py](direct/release.py) integrates [preset browsing](direct/browsing.py), compact display initialisation and the waveform display. It records the final writes relative to the factory input.
- [waveform.py](direct/waveform.py) links the [sender](direct/waveform_qnx.c) and [hooks](direct/waveform_hooks.s). [waveform_pic.py](direct/waveform_pic.py) generates the receiver and display routines, and [screen_lock_pic.py](direct/screen_lock_pic.py) generates Screen Lock.
- [Object provenance](direct/IMPLEMENTATION.md) describes the 15 cached helper objects. This build compiles the waveform code and reuses the pinned objects for earlier helpers. It does not recompile every helper from source.
- [Browser recipe](../website/README.md) explains how to regenerate the browser patcher.

## Verification

```sh
python3 -m unittest discover -s tests
python3 tools/check_browser_recipe.py
python3 tools/check_waveform.py
python3 tools/check_sender.py /path/to/PxUpdate_V2.2.2.2.9.bin
python3 tools/check_screen_lock.py /path/to/PxUpdate_V2.2.2.2.9.bin
```

The last two checks require Unicorn 2.1.4 and a host C compiler. They exercise waveform processing, emulated PIC instructions and queue scheduling. Hardware testing remains a separate step.
