import base64
import io
import sys

from PIL import Image
import pytest

from lamtools_core.library.everything import EverythingProvider
from lamtools_core.library.service import LibraryFileService


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file icons")
@pytest.mark.asyncio
async def test_library_thumbnails_use_embedded_executable_icon(tmp_path):
    no_icon = tmp_path / "placeholder.exe"
    no_icon.write_bytes(b"not an executable")
    service = LibraryFileService(None, EverythingProvider())
    results = (await service.thumbs([sys.executable, str(no_icon)]))["items"]
    png = results[0]
    assert png["mime"] == "image/png"
    with Image.open(io.BytesIO(base64.b64decode(png["data"]))) as icon:
        assert icon.size == (48, 48)
        assert icon.getchannel("A").getextrema() == (0, 255)
    assert not results[1]["data"]
