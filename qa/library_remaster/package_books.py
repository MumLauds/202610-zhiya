"""Build and verify reading previews and delivery archives from reviewed source art.

Requires Pillow, reportlab, pypdf, pypdfium2, and a locally installed embeddable CJK TTF.
Pass the delivery directory containing books/<edition>/sources and editorial materials.
"""
import argparse
import hashlib
import io
import json
import re
import shutil
import zipfile
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image
from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


REPO = Path(__file__).resolve().parents[2]
SEED = REPO / "data/seed"
MEDIA = REPO / "knowledge-base_v2.5/图片/内页"
TOTAL = "知芽馆藏绘本重制全集.zip"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def raster(path):
    with Image.open(path) as im:
        im.load()
        return im.size


def entries(folder):
    return sorted(path for path in folder.rglob("*") if path.is_file())


def wrap(text, font, size, available):
    lines = []
    line = ""
    for char in text:
        if line and pdfmetrics.stringWidth(line + char, font, size) > available and char not in "，。！？、；：”’）……":
            lines.append(line)
            line = ""
        line += char
    if line:
        lines.append(line)
    return lines


def preview(folder, spec, qa_dir):
    width, height, panel = 720, 650, 110
    pdf = folder / "preview.pdf"
    doc = canvas.Canvas(str(pdf), pagesize=(width, height), pageCompression=1)
    title = spec["title"]
    doc.setTitle(title)
    doc.setAuthor("知芽儿童绘本共读")
    texts = [title] + [page["text"] for page in spec["pages"]]
    glyphs = pdfmetrics.getFont("Reading").face.charToGlyph
    missing = {c for text in texts for c in text if not c.isspace() and not glyphs.get(ord(c))}
    if missing:
        raise ValueError(f"{folder.name} 字体缺少字形 {sorted(missing)}")
    mosaic = Image.new("RGB", (len(texts) * 180, 164), "#faf2e2")
    for number, text in enumerate(texts):
        picture = folder / ("cover.png" if number == 0 else f"pages/page-{number:03}.png")
        with Image.open(picture) as im:
            buffer = io.BytesIO()
            im.convert("RGB").save(buffer, "JPEG", quality=91, subsampling=0)
            buffer.seek(0)
            doc.drawImage(ImageReader(buffer), 0, panel, width=width, height=height-panel)
        doc.setFillColor(HexColor("#faf5e8"))
        doc.rect(0, 0, width, panel, stroke=0, fill=1)
        doc.setFillColor(HexColor("#34443a"))
        if number == 0:
            doc.setFont("Reading", 33)
            doc.drawCentredString(width/2, 46, title)
        else:
            lines = wrap(text, "Reading", 18, width-106)
            if len(lines) > 3:
                raise ValueError(f"{folder.name} P{number} 正文超过三行")
            doc.setFont("Reading", 18)
            for line_index, line in enumerate(lines):
                doc.drawCentredString(width/2, 48 + (len(lines)-1)*12 - line_index*24, line)
            doc.setFont("Reading", 9)
            doc.drawCentredString(width/2, 10, str(number))
        doc.showPage()
    doc.save()
    parsed = PdfReader(pdf)
    if len(parsed.pages) != len(texts):
        raise ValueError(f"{pdf}: 页数不符")
    with pdfium.PdfDocument(pdf) as reader:
        for number, (page, text) in enumerate(zip(parsed.pages, texts)):
            got = re.sub(r"\s+", "", page.extract_text())
            if got != re.sub(r"\s+", "", text) + (str(number) if number else ""):
                raise ValueError(f"{pdf} 第{number}页文本提取不符: {got!r}")
            fonts = page["/Resources"]["/Font"].get_object()
            if not any("/FontDescriptor" in f.get_object()
                       and "/FontFile2" in f.get_object()["/FontDescriptor"].get_object() for f in fonts.values()):
                raise ValueError(f"{pdf}: 中文 TrueType 字体未嵌入")
            page_view = reader[number]
            try:
                bitmap = page_view.render(scale=0.85)
                rendered = bitmap.to_pil().convert("RGB")
                bitmap.close()
            finally:
                page_view.close()
            if number == 1:
                rendered.save(qa_dir / f"{folder.name}-P1.jpg", quality=90)
            thumb = rendered.resize((180, 162), Image.Resampling.LANCZOS)
            mosaic.paste(thumb, (number*180, 0))
    mosaic.save(qa_dir / f"{folder.name}.jpg", quality=90)


def make_archive(target, members):
    partial = target.with_suffix(".partial")
    names = [name for _, name in members]
    if len(set(names)) != len(names):
        raise ValueError(f"{target}: 重复文件名")
    with zipfile.ZipFile(partial, "w", allowZip64=True) as archive:
        for path, name in members:
            compression = zipfile.ZIP_DEFLATED if path.suffix.lower() in {".md", ".json", ".csv", ".txt", ".py"} else zipfile.ZIP_STORED
            archive.write(path, name, compress_type=compression)
    with zipfile.ZipFile(partial) as archive:
        if archive.testzip() is not None or set(archive.namelist()) != set(names):
            raise ValueError(f"{partial}: CRC 或目录清单错误")
    partial.replace(target)


def package(root, key, qa_dir):
    folder = root / "books" / key
    spec_path = SEED / "library_upgrades" / f"{key}.json"
    spec = read_json(spec_path)
    record, = [book for book in read_json(SEED / "cover_mapping.json") if book["book_no"].replace("-", "") == key.split("-")[0]]
    for rel in ("story.md", "editorial/storyboard.md", "editorial/reading-questions.json"):
        if not (folder / rel).is_file():
            raise ValueError(f"{key}: 缺少 {rel}")
    if not entries(folder / "editorial/character-reference"):
        raise ValueError(f"{key}: 缺少角色参考")
    story = (folder / "story.md").read_text(encoding="utf-8-sig")
    story_cursor = 0
    question_data = read_json(folder / "editorial/reading-questions.json")
    questions = question_data.get("items", question_data.get("questions", [])) if isinstance(question_data, dict) else question_data
    numbers = [q["pageNumber"] for q in questions]
    if not numbers or numbers != sorted(set(numbers)) or min(numbers) < 1 or max(numbers) > len(spec["pages"]):
        raise ValueError(f"{key}: 共读提示页序不符")
    shutil.copyfile(spec_path, folder / "book.json")
    (folder / "pages").mkdir(exist_ok=True)
    refs = [spec["coverRef"]] + [p["imageRef"] for p in spec["pages"]]
    mapping = []
    seen = set()
    for number, ref in enumerate(refs):
        stem = f"P{number}" if number else "cover"
        app = REPO / ref
        if app.resolve().parent != (MEDIA / f"PIC-{key}").resolve():
            raise ValueError(f"{key} 引用了其他版的图片: {ref}")
        if not number:
            rel = "cover.png"
            text = spec["title"]
        else:
            page = spec["pages"][number-1]
            if page["pageNumber"] != number or page["defaultNextPageNumber"] != (number+1 if number<len(refs)-1 else None):
                raise ValueError(f"{key} P{number}: 项目版页序错误")
            text = page["text"]
            story_cursor = story.index(text, story_cursor) + len(text)
            rel = f"pages/page-{number:03}.png"
        src = folder / "sources" / f"{stem}.png"
        source_size = raster(src)
        if source_size[0] < 1200 or source_size[1] < 900 or raster(app) != (1200, 900):
            raise ValueError(f"{key} {stem}: 图片尺寸不符")
        checksum = sha(src)
        if checksum in seen:
            raise ValueError(f"{key} {stem}: 重复源图")
        seen.add(checksum)
        shutil.copyfile(app, folder / rel)
        mapping.append(dict(pageNumber=number, text=text, appFile=rel, repositoryRef=ref,
                            appPixels=[1200, 900], appSha256=sha(app), sourceFile=src.relative_to(folder).as_posix(),
                            sourcePixels=list(source_size), sourceSha256=checksum))
    preview(folder, spec, qa_dir)
    version = int(key.split("-v")[1])
    storyboard = (folder / "editorial/storyboard.md").read_text(encoding="utf-8-sig")
    paragraphs = [paragraph.strip() for paragraph in storyboard.split("\n\n") if paragraph.strip()]
    story_summary = next((paragraph.split("**新主题与脚本卡**", 1)[1].strip() for paragraph in paragraphs
                          if paragraph.startswith("**新主题与脚本卡**")),
                         next(paragraph for paragraph in paragraphs if not paragraph.startswith("#")))
    (folder / "README.md").write_text(
        f"# {spec['title']} · {key}\n\n本书保留公共书库种子身份 {record['book_no']}，种子书目 ID 为 {record['storybook_id']}。"
        f"本次交付第 {version} 版，共 {len(refs)-1} 页正文和独立封面。\n\n"
        f"## 本版内容\n\n{story_summary}\n\n主题为{'、'.join(spec['topics'])}。{spec['licenseNote']}\n\n"
        "打开 preview.pdf 可从封面顺序阅读。story.md 是逐页定稿，editorial 中保留分镜、角色参考与家长共读提示。"
        "阅读提示为编辑资料。sources 保存原图；cover.png 和 pages 是供应用加载的 1200×900 PNG。\n\n"
        f"## 在隔离环境导入\n\n1. 在配套知芽仓库中，将 book.json 对应到 data/seed/library_upgrades/{key}.json，"
        "按 manifest.json 的 repositoryRef 将本包应用图片放在对应目录。保留旧目录和原版本。\n"
        "2. 以现有管理员接口取得目标书当前发布版详情并保存为 detail.json。使用项目命令 "
        "`python database/prepare_original_pilot.py detail.json draft.json` 生成该环境的请求体。"
        "环境内实际书目 ID 和前版 ID 均从接口读取。"
        + ("若当前为 v1，先按原试点流程审核、发布 v2，再以 v2 详情准备本版。\n" if version==3 else "\n")
        + "3. 通过管理员草稿接口提交，重试使用原幂等键；逐页复核，按项目审核流程切换。"
        "回滚时在同一书目中重新选择上一版，核对当前版本 ID，保留已存在的会话及素材。\n\n"
        "## 验证\n\n打包时逐页解码并核对正文、下一页、页面比例、源图唯一性及文件校验值，"
        "同时重新打开 PDF 提取中文并渲染每一页，ZIP 通过 CRC 检查。"
        "双端应用验收、隔离库回切与生产状态见全库质量报告。\n", encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps(
        dict(bookKey=key, seedBookNo=record["book_no"], seedBookId=record["storybook_id"], title=spec["title"],
             version=version, pageCount=len(refs)-1, pages=mapping,
             files=[dict(path=p.relative_to(folder).as_posix(), bytes=p.stat().st_size, sha256=sha(p)) for p in entries(folder) if p.name!="manifest.json"]),
        indent=2, ensure_ascii=False)+"\n",encoding="utf-8")
    archive = root / "individual" / f"{key}.zip"
    archive.parent.mkdir(exist_ok=True)
    make_archive(archive, [(p, f"{key}/{p.relative_to(folder).as_posix()}") for p in entries(folder)])
    print(f"{key} {spec['title']}: {len(refs)} PDF pages, PNGs and CRC verified",flush=True)


def total(root, includes):
    packs = sorted((SEED / "library_upgrades").glob("*.json"))
    expected = {row["book_no"].replace("-", "") for row in read_json(SEED / "cover_mapping.json")}
    if {p.stem.split("-")[0] for p in packs} != expected or len(packs) != len(expected):
        raise ValueError("总包书目与完整种子馆藏不一致")
    members = []
    rows = []
    pictures = set()
    for p in packs:
        key = p.stem
        folder = root / "books" / key
        archive = root / "individual" / f"{key}.zip"
        manifest = read_json(folder / "manifest.json")
        if sha(p) != sha(folder/"book.json"):
            raise ValueError(f"{key}: 仓库数据在单册打包后有变更")
        for page in manifest["pages"]:
            for image_key in ("appSha256", "sourceSha256"):
                signature = (image_key, page[image_key])
                if signature in pictures:
                    raise ValueError(f"{key} 第 {page['pageNumber']} 页使用了重复图片")
                pictures.add(signature)
            if sha(REPO/page["repositoryRef"]) != page["appSha256"]:
                raise ValueError(f"{key}: 仓库应用图在单册打包后有变更")
        expected_files = {r["path"]: r["sha256"] for r in manifest["files"]}
        files = entries(folder)
        if set(expected_files) != {f.relative_to(folder).as_posix() for f in files if f.name!="manifest.json"}:
            raise ValueError(f"{key} 文件清单过期")
        with zipfile.ZipFile(archive) as z:
            if z.testzip() or set(z.namelist()) != {f"{key}/{f.relative_to(folder).as_posix()}" for f in files}:
                raise ValueError(f"{key} 独立包过期")
            for relative, digest in expected_files.items():
                with z.open(f"{key}/{relative}") as packed:
                    if hashlib.file_digest(packed, "sha256").hexdigest() != digest:
                        raise ValueError(f"{key}: {relative} 单册 ZIP 内字节与清单不一致")
            if z.read(f"{key}/manifest.json") != (folder/"manifest.json").read_bytes():
                raise ValueError(f"{key} 校验清单与独立包不一致")
        for f in files:
            rel = f.relative_to(folder).as_posix()
            if rel != "manifest.json" and sha(f) != expected_files[rel]:
                raise ValueError(f"{key} {rel} 在生成单册包后已修改")
            members.append((f, f"books/{key}/{rel}"))
        rows.append(f"| {key} | {manifest['title']} | {manifest['pageCount']} | [阅读预览](books/{key}/preview.pdf) | [清单](books/{key}/manifest.json) |")
    index = root/"index.md"
    index.write_text("# 知芽馆藏绘本重制全集\n\n共 "+str(len(rows))+" 册。每册的故事、图片、编辑资料和导入说明都在对应目录。"
                     "独立 ZIP 另存于交付根目录的 individual/，总包直接收录各书目录。\n\n"
                     "| 书目与版本 | 书名 | 正文页 | 预览 | 校验 |\n|---|---|---:|---|---|\n"+"\n".join(rows)+"\n\n"
                     +"\n".join(f"- [{rel}]({rel})" for rel in includes)+"\n",encoding="utf-8")
    downloads = root / "下载索引.md"
    links = [f"| {p.stem} | {read_json(p)['title']} | [下载单册](individual/{p.stem}.zip) | [阅读预览](books/{p.stem}/preview.pdf) |" for p in packs]
    downloads.write_text("# 知芽绘本交付下载索引\n\n"
                         f"[全套总包]({TOTAL}) · [书目与质量报告](index.md)\n\n"
                         "| 书目与版本 | 书名 | 独立 ZIP | 预览 PDF |\n|---|---|---|---|\n" + "\n".join(links) + "\n", encoding="utf-8")
    members.append((index,"index.md"))
    for rel in includes:
        path = root / rel
        if not path.is_file() or root not in path.resolve().parents or path.suffix.lower()==".zip":
            raise ValueError(f"无效总包附件 {rel}")
        members.append((path,path.relative_to(root).as_posix()))
    make_archive(root/TOTAL,members)
    print(f"{len(rows)} editions, {len(members)} files; complete ZIP CRC verified",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("delivery",type=Path)
    parser.add_argument("--font",type=Path,help="Chinese TrueType font with PDF embedding permission")
    parser.add_argument("--book",action="append",default=[])
    parser.add_argument("--total",action="store_true")
    parser.add_argument("--include",action="append",default=[],help="relative path of a reviewed suite-level report")
    args=parser.parse_args()
    delivery=args.delivery.resolve()
    if args.book:
        if not args.font: parser.error("--book requires --font")
        pdfmetrics.registerFont(TTFont("Reading",str(args.font)))
        qa=delivery/"preview-checks"
        qa.mkdir(exist_ok=True)
        for book in args.book:
            if not re.fullmatch(r"B\d{3}-v[1-9]\d*",book): parser.error("invalid edition key")
            package(delivery, book, qa)
    if args.total:
        total(delivery,args.include)
    elif not args.book:
        parser.error("use --book or --total")
