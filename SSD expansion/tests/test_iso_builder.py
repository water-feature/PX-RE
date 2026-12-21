"""Regression for a completed silent command following an unechoed shell prompt."""
import importlib.util,types,unittest
from pathlib import Path
from unittest.mock import patch
PATH=Path(__file__).resolve().parents[1]/'development/virtualbox-iso/build_host.py'
spec=importlib.util.spec_from_file_location('px_iso_build_host',PATH)
builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
class BuilderConsoleTests(unittest.TestCase):
    def test_status_marker_after_shell_prompt_is_recognised(self):
        console=builder.Console.__new__(builder.Console)
        console.buffer=b'PX# PX_HOST_case:0\n'
        sent=[];console.send=sent.append
        with patch.object(builder.uuid,'uuid4',return_value=types.SimpleNamespace(hex='case')):
            self.assertEqual(console.command('silent-command'),'PX# ')
        self.assertEqual(len(sent),1)
