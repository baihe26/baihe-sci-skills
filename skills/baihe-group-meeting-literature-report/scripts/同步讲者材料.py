"""从人工或制作定稿准备逐页内容表，再将讲者编写的内容绑定到实际页图。"""
import argparse
import hashlib
import json
import posixpath
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn as word_name
from docx.shared import Cm, Pt as WordPt, RGBColor as WordColor
from lxml import etree
from PIL import Image, ImageStat
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt


def source_key(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def visible_text(shapes):
    for shape in shapes:
        if shape.has_text_frame and shape.text.strip():
            yield shape.text.strip()
        if hasattr(shape, 'shapes'):
            yield from visible_text(shape.shapes)


def prepare(source, target):
    prs = Presentation(source)
    pages = []
    for index, slide in enumerate(prs.slides, 1):
        pages.append(dict(页=index, 页ID=slide.slide_id, 页内原文=list(visible_text(slide.shapes)),
                          标题='', 白话='', 台上讲='', 红字重点='', 指图=[], 追问='', 过渡='', 用时秒=0))
    with target.open('x', encoding='utf-8') as stream:
        json.dump(dict(正式稿指纹=source_key(source), 页表=pages), stream, ensure_ascii=False, indent=2)


def verify(source, content, prs):
    if content.get('正式稿指纹') != source_key(source):
        raise ValueError('正式稿已改变。重新取页，并按最终页图迁移仍适用的讲解。')
    pages = content['页表']
    if len(pages) != len(prs.slides):
        raise ValueError('讲解条目与正式稿页数不一致。')
    for i, (p, slide) in enumerate(zip(pages, prs.slides), 1):
        if (p['页'], p['页ID']) != (i, slide.slide_id):
            raise ValueError(f'第 {i} 页顺序或来源不匹配。')
        if not all(isinstance(p[k], str) and p[k].strip() for k in ['标题','白话','台上讲','红字重点']):
            raise ValueError(f'第 {i} 页尚缺讲者内容。')
        if p['红字重点'] not in p['台上讲']:
            raise ValueError(f'第 {i} 页红字应是台上讲稿中的原句。')
        if not p['指图']:
            raise ValueError(f'第 {i} 页请补起讲位置或收口提示。')
        for step in p['指图']:
            if not step['提示'].strip():
                raise ValueError(f'第 {i} 页缺指图提示。')
            point = step.get('点')
            if point is not None and (len(point) != 2 or not all(isinstance(v,(int,float)) and 0<=v<=1 for v in point)):
                raise ValueError(f'第 {i} 页标记位置超出原页。')
    return pages


def render(source, destination, prs, pdf=False):
    import win32com.client
    app = win32com.client.Dispatch('PowerPoint.Application')
    # Close only the read-only presentation opened here. Leave the user's application running.
    presentation = app.Presentations.Open(str(source.resolve()), True, False, False)
    try:
        if presentation.Slides.Count != len(prs.slides):
            raise ValueError('原生渲染页数与页表不符。')
        height = round(1600*prs.slide_height/prs.slide_width)
        for n in range(1,presentation.Slides.Count+1):
            presentation.Slides(n).Export(str(destination/f'{n}.png'),'PNG',1600,height)
        if pdf:
            presentation.SaveAs(str(destination/'正式放映版.pdf'),32)
    finally:
        presentation.Close()


def notes_doc(pages, folder, target):
    doc = Document()
    normal = doc.styles['Normal']
    normal.font.name = '微软雅黑'
    normal._element.get_or_add_rPr().rFonts.set(word_name('w:eastAsia'),'微软雅黑')
    normal.font.size = WordPt(11)
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    for p in pages:
        if p['页']>1:
            doc.add_page_break()
        title = doc.add_paragraph()
        title.paragraph_format.keep_with_next = True
        run = title.add_run(f"第 {p['页']:02} 页　{p['标题']}")
        run.bold = True
        run.font.size = WordPt(16)
        doc.add_picture(str(folder/f"{p['页']}.png"),width=Cm(17))
        for label,body in [('先弄懂',p['白话']),('台上可以这样讲',p['台上讲']),
                            ('指图顺序','　'.join(f"{n}. {s['提示']}" for n,s in enumerate(p['指图'],1))),
                            ('如果被问到',p.get('追问')),('接下页',p.get('过渡'))]:
            if not body:
                continue
            para = doc.add_paragraph()
            para.add_run(label+'　').bold = True
            if label=='台上可以这样讲':
                before,focus,after=body.partition(p['红字重点'])
                para.add_run(before)
                r=para.add_run(focus)
                r.bold=True
                r.font.color.rgb=WordColor.from_string('AA2027')
                para.add_run(after)
            else:
                para.add_run(body)
        if p.get('用时秒'):
            doc.add_paragraph(f"建议讲述约 {p['用时秒']} 秒")
    doc.save(target)


def paint(shape, color):
    shape.fill.solid()
    shape.fill.fore_color.rgb = RGBColor.from_string(color)
    shape.line.fill.background()


def text_box(slide, text, x, y, width, height, size, color, bold=False):
    shape = slide.shapes.add_textbox(int(x),int(y),int(width),int(height))
    f = shape.text_frame
    f.word_wrap = True
    f.margin_left=f.margin_right=Pt(1)
    p=f.paragraphs[0]
    p.text=text
    p.font.name='Microsoft YaHei'
    p.font.size=Pt(size)
    p.font.bold=bold
    p.font.color.rgb=RGBColor.from_string(color)
    return shape


def nearby_space(image, point):
    # Look only a marker-width or so away, keeping the callout tied to the nominated target.
    width, height = image.size
    radius = max(2, round(.025*height))
    cx, cy = point[0]*width, point[1]*height
    options = []
    for dx in (0,-1,1,-2,2):
        for dy in (0,-1,1,-2,2):
            x = max(radius,min(width-radius,round(cx+dx*radius)))
            y = max(radius,min(height-radius,round(cy+dy*radius)))
            stat = ImageStat.Stat(image.crop((x-radius,y-radius,x+radius,y+radius)))
            contrast = stat.stddev[0]
            distance = ((x-cx)**2+(y-cy)**2)**.5/radius
            score = contrast + .13*(255-stat.mean[0]) + 3*distance
            options.append((score,x/width,y/height))
    _,px,py = min(options)
    return px,py


def annotations(p, width, height, rail, image):
    # Generate editable shapes on a scratch page; only these shapes enter the copied package.
    tmp = Presentation()
    slide = tmp.slides.add_slide(tmp.slide_layouts[6])
    paint(slide.shapes.add_shape(MSO_SHAPE.RECTANGLE,width,0,rail,height),'EDF3F6')
    u=height/6858000
    left=width+.075*rail
    usable=.85*rail
    text_box(slide,'这页怎么讲',left,.045*height,usable,.08*height,24*u,'143755',True)
    steps=p['指图']
    slot=.66*height/len(steps)
    for j,step in enumerate(steps):
        y=.15*height+j*slot
        text_box(slide,f"{j+1}　{step['提示']}",left,y,usable,slot,17*u,'204860')
        if step.get('点') is not None:
            px,py=nearby_space(image,step['点'])
            size=int(.048*height)
            x=max(0,min(width-size,int(px*width-size/2)))
            y=max(0,min(height-size,int(py*height-size/2)))
            dot=slide.shapes.add_shape(MSO_SHAPE.OVAL,x,y,size,size)
            paint(dot,'A33622')
            f=dot.text_frame
            f.margin_left=f.margin_right=f.margin_top=f.margin_bottom=0
            f.vertical_anchor=MSO_ANCHOR.MIDDLE
            para=f.paragraphs[0]
            para.alignment=PP_ALIGN.CENTER
            para.text=str(j+1)
            para.font.size=Pt(14*u)
            para.font.bold=True
            para.font.color.rgb=RGBColor.from_string('FFFFFF')
    text_box(slide,p['红字重点'],left,.81*height,usable,.17*height,15*u,'9B3025',True)
    return slide.shapes


def guide(source, pages, prs, target, images):
    ns={'p':'http://schemas.openxmlformats.org/presentationml/2006/main'}
    w,h=prs.slide_width,prs.slide_height
    rail=int(.39*w)
    with ZipFile(source) as origin, ZipFile(target,'w') as output:
        edits={}
        root=etree.fromstring(origin.read('ppt/presentation.xml'))
        root.find('p:sldSz',ns).set('cx',str(w+rail))
        root.find('p:sldSz',ns).attrib.pop('type',None)
        edits['ppt/presentation.xml']=root
        rels = etree.fromstring(origin.read('ppt/_rels/presentation.xml.rels'))
        targets = {r.get('Id'): r.get('Target') for r in rels}
        rid = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
        # Office retains nonconsecutive part names after manual deletion and reordering.
        slide_ids = root.findall('p:sldIdLst/p:sldId', ns)
        for slide_id,p in zip(slide_ids,pages):
            target = targets[slide_id.get(rid)]
            part = posixpath.normpath(posixpath.join('ppt',target)).lstrip('/')
            root=etree.fromstring(origin.read(part))
            tree=root.find('p:cSld/p:spTree',ns)
            max_id=max(int(node.get('id')) for node in tree.iterfind('.//p:cNvPr',ns))
            with Image.open(images/f"{p['页']}.png") as image:
                shapes = annotations(p,w,h,rail,image.convert('L'))
            for shape in shapes:
                node=deepcopy(shape._element)
                max_id+=1
                prop=node.find('.//p:cNvPr',ns)
                prop.set('id',str(max_id))
                prop.set('name',f'讲解提示 {max_id}')
                ext=tree.find('p:extLst',ns)
                if ext is None:
                    tree.append(node)
                else:
                    tree.insert(tree.index(ext),node)
            edits[part]=root
        for info in origin.infolist():
            data=etree.tostring(edits[info.filename],encoding='UTF-8',xml_declaration=True,standalone=True) if info.filename in edits else origin.read(info)
            output.writestr(info,data)


def build(source, manifest, dest, pdf):
    if dest.exists():
        raise FileExistsError('交付目录已存在；请使用新目录。')
    prs=Presentation(source)
    pages=verify(source,json.loads(manifest.read_text(encoding='utf-8-sig')),prs)
    with TemporaryDirectory(prefix='组会配套_',dir=dest.parent) as tmp:
        stage=Path(tmp)
        deliver=stage/'交付'
        deliver.mkdir()
        render(source,stage,prs,pdf)
        notes_doc(pages,stage,deliver/'逐页图解讲稿.docx')
        guide(source,pages,prs,deliver/'标记式讲解版.pptx',stage)
        if pdf:
            (stage/'正式放映版.pdf').rename(deliver/'正式放映版.pdf')
        deliver.rename(dest)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    cmd=parser.add_subparsers(dest='mode',required=True)
    prep=cmd.add_parser('取页');prep.add_argument('正式稿',type=Path);prep.add_argument('页表',type=Path)
    make=cmd.add_parser('出稿');make.add_argument('正式稿',type=Path);make.add_argument('页表',type=Path);make.add_argument('新目录',type=Path);make.add_argument('--含PDF',action='store_true')
    args=parser.parse_args()
    if args.mode=='取页':
        prepare(args.正式稿,args.页表)
    else:
        build(args.正式稿,args.页表,args.新目录,args.含PDF)
