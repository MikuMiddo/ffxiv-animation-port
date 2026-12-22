"""Read a specific Havok section through a caller-selected XAT executable."""

from contextlib import contextmanager
from pathlib import Path
import subprocess
import tempfile


@contextmanager
def converted_xml(executable, payload):
    exe = Path(executable).resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        hkx = Path(tmp).resolve() / 'payload.hkx'
        xml = hkx.with_suffix('.xml')
        hkx.write_bytes(payload)
        try:
            result = subprocess.run([str(exe), 'toXMLFile', str(hkx), str(xml)],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        except subprocess.TimeoutExpired as error:
            raise ValueError('XAT readback timed out') from error
        if result.returncode or not xml.is_file():
            raise ValueError(f'XAT toXMLFile failed (exit {result.returncode}), no verified readback')
        yield xml


def protect_inputs(output, *inputs):
    if output and output.exists() and any(output.samefile(p) for p in inputs if p):
        raise ValueError('Report must not overwrite an input')
