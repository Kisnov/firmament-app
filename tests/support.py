from contextlib import contextmanager
from pathlib import Path
import shutil
import uuid


@contextmanager
def temporary():
    folder = Path(__file__).resolve().parents[1] / "state" / uuid.uuid4().hex
    folder.mkdir(parents=True)
    try:
        yield folder
    finally:
        shutil.rmtree(folder)
