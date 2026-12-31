"""DOCX/PPTX 高级转换：手写最小 OOXML 包覆盖合并单元格、脚注、批注、修订、
超链接、图片 alt、备注、表格与 slide-range。"""
import base64
import zipfile

from conftest import load_script

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAFgwJ/l6v2AAAAAElFTkSuQmCC"
)

DOCX_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="%s">
  <w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>
  <w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="标题 2"/></w:style>
  <w:style w:type="paragraph" w:styleId="ListBullet"><w:name w:val="List Bullet"/></w:style>
  <w:style w:type="paragraph" w:styleId="ListNumber"><w:name w:val="List Number"/></w:style>
</w:styles>""" % W


def make_raw_docx(path, body_xml, rels_extra="", footnotes=None, endnotes=None,
                  comments=None, image=None):
    types = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Default Extension="png" ContentType="image/png"/>',
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>',
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>',
    ]
    if footnotes is not None:
        types.append('<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>')
    if endnotes is not None:
        types.append('<Override PartName="/word/endnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml"/>')
    if comments is not None:
        types.append('<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>')
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        + "".join(types) + "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        + rels_extra + "</Relationships>"
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="%s" xmlns:r="%s" xmlns:wp="%s" xmlns:a="%s" '
        'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        "<w:body>%s<w:sectPr/></w:body></w:document>" % (W, R, WP, A, body_xml)
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("word/document.xml", document)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/styles.xml", DOCX_STYLES)
        if footnotes is not None:
            z.writestr("word/footnotes.xml", footnotes)
        if endnotes is not None:
            z.writestr("word/endnotes.xml", endnotes)
        if comments is not None:
            z.writestr("word/comments.xml", comments)
        if image is not None:
            z.writestr("word/media/pic.png", image)
    return path


def test_docx_merged_cells_headings_and_lists(tmp_path):
    body = """
    <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>总览报告</w:t></w:r></w:p>
    <w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>二级小节</w:t></w:r></w:p>
    <w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>一级项</w:t></w:r></w:p>
    <w:p><w:pPr><w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>子项</w:t></w:r></w:p>
    <w:tbl>
      <w:tr>
        <w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p><w:r><w:t>合并表头</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>备注</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr><w:p><w:r><w:t>分类A</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>值1</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>备注1</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc>
        <w:tc><w:p><w:r><w:t>值2</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>备注2</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>"""
    src = make_raw_docx(tmp_path / "merge.docx", body)
    md = load_script("docx_pptx_to_md").convert_docx(
        str(src), str(tmp_path / "assets"), "merge")
    assert "# 总览报告" in md
    assert "## 二级小节" in md
    assert "- 一级项" in md
    assert "  - 子项" in md
    assert "| 合并表头 | 合并表头 | 备注 |" in md
    assert "| --- | --- | --- |" in md
    assert "| 分类A | 值1 | 备注1 |" in md
    assert "|  | 值2 | 备注2 |" in md


def test_docx_footnotes_and_endnotes(tmp_path):
    body = """
    <w:p>
      <w:r><w:t>正文</w:t></w:r>
      <w:r><w:footnoteReference w:id="1"/></w:r>
      <w:r><w:t>后续</w:t></w:r>
      <w:r><w:endnoteReference w:id="1"/></w:r>
    </w:p>"""
    footnotes = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:footnotes xmlns:w="%s">'
        '<w:footnote w:id="1"><w:p><w:r><w:t>脚注说明</w:t></w:r></w:p></w:footnote>'
        "</w:footnotes>" % W
    )
    endnotes = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:endnotes xmlns:w="%s">'
        '<w:endnote w:id="1"><w:p><w:r><w:t>尾注说明</w:t></w:r></w:p></w:endnote>'
        "</w:endnotes>" % W
    )
    src = make_raw_docx(tmp_path / "notes.docx", body, footnotes=footnotes, endnotes=endnotes)
    md = load_script("docx_pptx_to_md").convert_docx(
        str(src), str(tmp_path / "assets"), "notes")
    assert "正文[^1]" in md and "后续[^2]" in md
    assert "[^1]: 脚注说明" in md
    assert "[^2]: 尾注说明" in md


def test_docx_comments_require_flag(tmp_path):
    body = """
    <w:p><w:r><w:t>正文段落。</w:t></w:r>
      <w:commentRangeStart w:id="0"/>
      <w:commentReference w:id="0"/>
    </w:p>"""
    comments = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:comments xmlns:w="%s">'
        '<w:comment w:id="0" w:author="审阅人"><w:p><w:r><w:t>请核实数据</w:t></w:r></w:p></w:comment>'
        "</w:comments>" % W
    )
    src = make_raw_docx(tmp_path / "comments.docx", body, comments=comments)
    mod = load_script("docx_pptx_to_md")
    plain = mod.convert_docx(str(src), str(tmp_path / "assets"), "c1")
    assert "批注" not in plain and "请核实数据" not in plain
    md = mod.convert_docx(str(src), str(tmp_path / "assets"), "c2", with_comments=True)
    assert "> 批注：请核实数据" in md


def test_docx_tracked_changes_accept_and_warn(tmp_path, capsys):
    body = """
    <w:p>
      <w:r><w:t>保留</w:t></w:r>
      <w:ins w:id="1" w:author="A"><w:r><w:t>新增</w:t></w:r></w:ins>
      <w:del w:id="2" w:author="A"><w:r><w:delText>删掉</w:delText></w:r></w:del>
    </w:p>"""
    src = make_raw_docx(tmp_path / "rev.docx", body)
    mod = load_script("docx_pptx_to_md")
    md = mod.convert_docx(str(src), str(tmp_path / "assets"), "r1")
    err = capsys.readouterr().err
    assert "保留新增" in md and "删掉" not in md
    assert "修订" in err and "--accept-revisions" in err

    md2 = mod.convert_docx(str(src), str(tmp_path / "assets"), "r2", accept_revisions=True)
    err2 = capsys.readouterr().err
    assert "保留新增" in md2 and "删掉" not in md2
    assert "修订" not in err2


def test_docx_hyperlink_and_image_alt(tmp_path):
    body = """
    <w:p><w:r><w:t>访问</w:t></w:r>
      <w:hyperlink r:id="rIdLink"><w:r><w:t>官网</w:t></w:r></w:hyperlink>
    </w:p>
    <w:p><w:r><w:drawing><wp:inline>
      <wp:docPr id="1" name="Picture 1" descr="示意图片"/>
      <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">
        <pic:pic>
          <pic:nvPicPr><pic:cNvPr id="2" name="pic"/><pic:cNvPicPr/></pic:nvPicPr>
          <pic:blipFill><a:blip r:embed="rIdImg"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
          <pic:spPr/>
        </pic:pic>
      </a:graphicData></a:graphic>
    </wp:inline></w:drawing></w:r></w:p>"""
    rels_extra = (
        '<Relationship Id="rIdLink" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
        'Target="https://example.com" TargetMode="External"/>'
        '<Relationship Id="rIdImg" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
        'Target="media/pic.png"/>'
    )
    src = make_raw_docx(tmp_path / "link.docx", body, rels_extra=rels_extra, image=PNG_1X1)
    mod = load_script("docx_pptx_to_md")
    md = mod.convert_docx(str(src), str(tmp_path / "assets_link"), "link")
    assert "[官网](https://example.com)" in md
    assert "![示意图片](" in md
    assert list((tmp_path / "assets_link").iterdir())


# ---------------------------------------------------------------- PPTX

def _slide_xml(title="", body="", table_rows=None, picture_alt=None):
    parts = []
    if title:
        parts.append(
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            '<p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>'
            '<a:p><a:r><a:t>%s</a:t></a:r></a:p></p:txBody></p:sp>' % title
        )
    if body:
        parts.append(
            '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Body"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            '<p:nvPr><p:ph idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>'
            '<a:p><a:r><a:t>%s</a:t></a:r></a:p></p:txBody></p:sp>' % body
        )
    if table_rows:
        grid = "".join('<a:gridCol w="1000000"/>' for _ in table_rows[0])
        rows_xml = []
        for row in table_rows:
            cells = "".join(
                '<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>%s</a:t></a:r></a:p>'
                '</a:txBody><a:tcPr/></a:tc>' % c for c in row
            )
            rows_xml.append('<a:tr h="300000">%s</a:tr>' % cells)
        parts.append(
            '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="4" name="Table 1"/>'
            '<p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/>'
            '</p:nvGraphicFramePr><p:xfrm><a:off x="0" y="2000000"/><a:ext cx="2000000" cy="600000"/></p:xfrm>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">'
            '<a:tbl><a:tblPr/><a:tblGrid>%s</a:tblGrid>%s</a:tbl></a:graphicData></a:graphic>'
            '</p:graphicFrame>' % (grid, "".join(rows_xml))
        )
    if picture_alt is not None:
        parts.append(
            '<p:pic><p:nvPicPr><p:cNvPr id="5" name="Picture 1" descr="%s"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
            '<p:blipFill><a:blip r:embed="rIdImg"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            '<p:spPr><a:xfrm><a:off x="0" y="3000000"/><a:ext cx="100000" cy="100000"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>' % picture_alt
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sld xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"><p:cSld><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr/>%s</p:spTree></p:cSld>'
        '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
        % (A, R, P, "".join(parts))
    )


def _notes_xml(text):
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:notes xmlns:a="%s" xmlns:p="%s" xmlns:r="%s"><p:cSld><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr/><p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes"/><p:cNvSpPr/>'
        '<p:nvPr><p:ph type="body" idx="2"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody>'
        '<a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>%s</a:t></a:r></a:p>'
        '</p:txBody></p:sp></p:spTree></p:cSld></p:notes>' % (A, P, R, text)
    )


THEME = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<a:theme xmlns:a="%s" name="T"><a:themeElements>'
    '<a:clrScheme name="C">'
    '<a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>'
    '<a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
    '<a:dk2><a:srgbClr val="44546A"/></a:dk2><a:lt2><a:srgbClr val="E7E6E6"/></a:lt2>'
    '<a:accent1><a:srgbClr val="4472C4"/></a:accent1><a:accent2><a:srgbClr val="ED7D31"/></a:accent2>'
    '<a:accent3><a:srgbClr val="A5A5A5"/></a:accent3><a:accent4><a:srgbClr val="FFC000"/></a:accent4>'
    '<a:accent5><a:srgbClr val="5B9BD5"/></a:accent5><a:accent6><a:srgbClr val="70AD47"/></a:accent6>'
    '<a:hlink><a:srgbClr val="0563C1"/></a:hlink><a:folHlink><a:srgbClr val="954F72"/></a:folHlink>'
    '</a:clrScheme><a:fontScheme name="F">'
    '<a:majorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
    '<a:minorFont><a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont>'
    '</a:fontScheme><a:fmtScheme name="S">'
    '<a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
    '<a:lnStyleLst><a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
    '<a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
    '<a:ln w="6350"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
    '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle>'
    '<a:effectStyle><a:effectLst/></a:effectStyle>'
    '<a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
    '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>'
    '</a:fmtScheme></a:themeElements></a:theme>' % A
)

SPTREE = (
    '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr/></p:spTree>'
)


def make_raw_pptx(path, slides):
    """slides: 每个元素是 dict(title/body/table/picture_alt/notes)。"""
    types = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Default Extension="png" ContentType="image/png"/>',
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
    ]
    pres_rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>',
    ]
    sld_ids = []
    for i, spec in enumerate(slides, 1):
        types.append(
            '<Override PartName="/ppt/slides/slide%d.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>' % i
        )
        pres_rels.append(
            '<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide%d.xml"/>' % (i + 1, i)
        )
        sld_ids.append('<p:sldId id="%d" r:id="rId%d"/>' % (255 + i, i + 1))
        if spec.get("notes"):
            types.append(
                '<Override PartName="/ppt/notesSlides/notesSlide%d.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>' % i
            )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        + "".join(types) + "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
        "</Relationships>"
    )
    presentation = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:a="%s" xmlns:r="%s" xmlns:p="%s">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        '<p:sldIdLst>%s</p:sldIdLst><p:sldSz cx="9144000" cy="6858000"/>'
        '<p:notesSz cx="6858000" cy="9144000"/></p:presentation>'
        % (A, R, P, "".join(sld_ids))
    )
    pres_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(pres_rels) + "</Relationships>"
    )
    master = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldMaster xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"><p:cSld>%s</p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
        'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" '
        'hlink="hlink" folHlink="folHlink"/>'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
        '</p:sldMaster>' % (A, R, P, SPTREE)
    )
    master_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
        "</Relationships>"
    )
    layout = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldLayout xmlns:a="%s" xmlns:r="%s" xmlns:p="%s" type="title" preserve="1">'
        '<p:cSld name="Layout">%s</p:cSld>'
        '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>' % (A, R, P, SPTREE)
    )
    layout_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("ppt/presentation.xml", presentation)
        z.writestr("ppt/_rels/presentation.xml.rels", pres_rels_xml)
        z.writestr("ppt/slideMasters/slideMaster1.xml", master)
        z.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", master_rels)
        z.writestr("ppt/slideLayouts/slideLayout1.xml", layout)
        z.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", layout_rels)
        z.writestr("ppt/theme/theme1.xml", THEME)
        for i, spec in enumerate(slides, 1):
            z.writestr("ppt/slides/slide%d.xml" % i, _slide_xml(
                spec.get("title", ""), spec.get("body", ""),
                spec.get("table"), spec.get("picture_alt")))
            slide_rels = [
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>',
            ]
            if spec.get("notes"):
                slide_rels.append(
                    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide%d.xml"/>' % i
                )
                z.writestr("ppt/notesSlides/notesSlide%d.xml" % i, _notes_xml(spec["notes"]))
                z.writestr("ppt/notesSlides/_rels/notesSlide%d.xml.rels" % i,
                           '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                           '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                           '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
                           'Target="../slides/slide%d.xml"/></Relationships>' % i)
            if spec.get("picture_alt") is not None:
                slide_rels.append(
                    '<Relationship Id="rIdImg" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image%d.png"/>' % i
                )
                z.writestr("ppt/media/image%d.png" % i, PNG_1X1)
            z.writestr("ppt/slides/_rels/slide%d.xml.rels" % i,
                       '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       + "".join(slide_rels) + "</Relationships>")
    return path


def test_pptx_notes_table_alt_and_title(tmp_path):
    src = make_raw_pptx(tmp_path / "deck.pptx", [{
        "title": "季度总结",
        "body": "正文要点",
        "table": [["列A", "列B"], ["1", "2"]],
        "picture_alt": "架构图",
        "notes": "记得强调时间节点",
    }])
    mod = load_script("docx_pptx_to_md")
    md = mod.convert_pptx(str(src), str(tmp_path / "assets"), "deck")
    assert md.startswith("# deck\n")
    assert "## 第 1 页" in md
    assert "## 季度总结" in md
    assert "正文要点" in md
    assert "| 列A | 列B |" in md
    assert "| --- | --- |" in md
    assert "| 1 | 2 |" in md
    assert "![架构图](" in md
    assert "> 备注：记得强调时间节点" in md
    assert "演讲者备注" in md

    no_notes = mod.convert_pptx(str(src), str(tmp_path / "assets2"), "deck", notes=False)
    assert "记得强调时间节点" not in no_notes
    assert "备注" not in no_notes


def test_pptx_slide_range_selects_pages(tmp_path):
    src = make_raw_pptx(tmp_path / "range.pptx", [
        {"title": "第一页", "body": "内容一"},
        {"title": "第二页", "body": "内容二", "notes": "备注二"},
        {"title": "第三页", "body": "内容三"},
    ])
    mod = load_script("docx_pptx_to_md")
    md = mod.convert_pptx(str(src), str(tmp_path / "assets"), "range", slide_range="2-3")
    assert "第一页" not in md and "内容一" not in md
    assert "## 第 2 页" in md and "## 第 3 页" in md
    assert "## 第 1 页" not in md
    assert "第二页" in md and "第三页" in md
    assert "> 备注：备注二" in md
