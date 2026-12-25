# -*- coding: utf-8 -*-
"""上传的谱子原图留着（12-15），不用连网站：图片原样留下、记下文件名；网页上下载不到（照片里可能有拍摄地点）；PDF 只留 score.pdf；打不开的不留"""
import io
import json
import os
import tempfile

os.environ.setdefault("SINGING_DATA", tempfile.mkdtemp())   # import app 之前：别在本机网站文件夹里建 data
import app  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402


@pytest.fixture
def site(tmp_path, monkeypatch):
    """一个空的数据目录；识谱先不真做"""
    (tmp_path / "jobs").mkdir()
    monkeypatch.setattr(app, "DATA", str(tmp_path))
    monkeypatch.setattr(app, "JOBS", str(tmp_path / "jobs"))
    monkeypatch.setattr(app, "ocr_enabled", lambda: True)
    monkeypatch.setattr(app, "take_ocr_quota", lambda: True)
    monkeypatch.setattr(app, "note_device", lambda *a, **k: None)
    monkeypatch.setattr(app, "submit_ocr", lambda jid: None)
    monkeypatch.setattr(app, "MIN_FREE_GB", 0)
    client = TestClient(app.app)
    client.cookies.set("sid", "5e9a" + "0" * 27 + "2")
    return client, tmp_path / "jobs"


def photo():
    """一张带拍摄地点的照片"""
    im, buf = Image.new("RGB", (300, 200), "white"), io.BytesIO()
    exif = Image.Exif()
    exif.get_ifd(0x8825)[1] = "N"
    im.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def send(client, name, data, ctype):
    """只传谱子（歌唱示范）"""
    return client.post("/upload", data={"mode": "demo", "score": "__image__"}, files={"score_image": (name, data, ctype)}, follow_redirects=False)


def test_original_image_is_kept_but_not_served(site):
    client, jobs = site
    data = photo()
    r = send(client, "76 马槽圣婴.jpg", data, "image/jpeg")
    assert r.status_code == 303, r.text
    d = next(jobs.iterdir())
    assert (d / "upload_image").read_bytes() == data
    assert json.loads((d / "job.json").read_text(encoding="utf-8"))["score_name"] == "76 马槽圣婴.jpg"
    assert client.get(f"/job/{d.name}/file/upload_image").status_code == 404
    for url in (f"/job/{d.name}/file/score_image.png", f"/job/{d.name}/score_file"):   # 网页上给的是去掉地点的
        got = client.get(url)
        assert got.status_code == 200
        assert not Image.open(io.BytesIO(got.content)).getexif().get_ifd(0x8825)


def test_pdf_is_kept_once(site):
    client, jobs = site
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), "white").save(buf, "PDF")
    assert send(client, "谱子.pdf", buf.getvalue(), "application/pdf").status_code == 303
    d = next(jobs.iterdir())
    assert (d / "score.pdf").read_bytes() == buf.getvalue() and not (d / "upload_image").exists()


def test_broken_file_leaves_nothing(site):
    client, jobs = site
    assert send(client, "坏的.jpg", b"not an image", "image/jpeg").status_code == 400
    assert not list(jobs.iterdir())
