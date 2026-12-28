"""Build fictional structured test documents for two independent office exercises."""
from pathlib import Path
import fitz, os, json
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
ROOT=Path(__file__).resolve().parent
FONT=os.getenv("CJK_FONT","/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
# Subset the source Chinese font before embedding. The generated OTF is temporary.
from fontTools import subset
from fontTools.ttLib import TTFont
import tempfile
tmp=tempfile.TemporaryDirectory()
face=TTFont(FONT,fontNumber=2)
keep=subset.Subsetter(options=subset.Options(retain_gids=True))
keep.populate(text=Path(__file__).read_text(encoding='utf8')+''.join(map(chr,range(32,127))))
keep.subset(face)
FONT=str(Path(tmp.name)/'Han.otf')
face.save(FONT)
font=fitz.Font(fontfile=FONT)
navy=(0.04,0.14,0.26)
teal=(0,0.42,0.44)
grey=(0.23,0.30,0.38)
# Label, comparator, target, unit, evidence and test method. No production policy values.
REQ=[
("无纸化终端数量","GE",36,"台","按会议室资产台账核对在用座席，备用机不计入本项"),
("显示屏有效亮度","GE",500,"尼特","在统一会议预设下实测中心点，排除展厅模式"),
("交付周期","LE",30,"天","以订单确认次日起算，记录送抵指定楼层的日期"),
("无线话筒数量","GE",12,"支","逐个核对手持编号及电池仓，领夹发射器单独列示"),
("接入端口","GE",48,"个","按设备清单核对有线下行端口，不含级联和管理口"),
("主屏可视宽度","GE",380,"厘米","按有效发光区域测量，装饰边框宽度扣除"),
("整机保修","GE",36,"个月","核对保修起算日及末日，覆盖备件与上门人工"),
("故障响应","LE",60,"分钟","按服务台首次收到报障至受理人员回电的间隔计时"),
("主会场摄像机","GE",4,"台","按云台设备序列号查验，区分固定广角与跟踪摄像机"),
("画面端到端延迟","LE",150,"毫秒","采用同源时钟拍摄发送与显示端画面，保留原始记录"),
("会议并发容量","GE",120,"人","以同时在线且双向音频可用为准，不计旁听直播人数"),
("屏幕刷新率","GE",60,"赫兹","先确认输入源帧率，再读取终端实际输出模式"),
("回声消除通道","GE",16,"路","按同时启用的独立处理通道核算，排除未授权扩展"),
("音频输入接口","GE",24,"个","实际接入模拟音源并留存路由对应表"),
("远端协作终端","GE",8,"台","按分会场实到设备核算，同一设备不得跨楼层重复计数"),
("功放额定功率","GE",300,"瓦","以规定负载下的连续输出为准，峰值不可替代"),
("机柜可用空间","GE",18,"单元","扣除原有设备和不可占用的散热位置"),
("备用电源续航","GE",45,"分钟","按投运负载执行断电切换试验，留存起止时间"),
("驻场支持","GE",10,"工作日","查验驻场签到记录，同日多人到场仍按一天计算"),
("操作培训","GE",6,"场","按正式签到及课程记录核对，重复演示不重复计入"),
("巡检间隔","LE",90,"天","以连续两份正式巡检记录日期之差核验"),
("竣工图纸套数","GE",3,"套","按签收清单核对完整套数，校阅稿单列"),
("备件交付周期","LE",48,"小时","从服务工单确认缺件至园区签收可用备件"),
("最终验收材料","GE",5,"份","逐项核对签字版交接记录，电子副本不重复计数")]
def put(p,x,y,text,sz=12,col=navy):
    p.insert_text((x,y),text,fontname="ZH",fontfile=FONT,fontsize=sz,color=col)
def para(p,x,y,body,w=480,sz=12):
    line=''
    for ch in body:
        if font.text_length(line+ch,fontsize=sz)>w:
            put(p,x,y,line,sz,grey); line='';y+=21
        line+=ch
    if line:put(p,x,y,line,sz,grey)
    return y+24
def page(d,project,title,subtitle):
    p=d.new_page(width=596,height=842)
    p.draw_rect((0,0,596,9),fill=teal,color=None)
    put(p,50,53,project+'   /   合成办公演练',11,teal)
    put(p,50,107,title,22)
    put(p,50,142,subtitle,13,grey)
    p.draw_line((50,165),(544,165),color=(.69,.8,.84))
    put(p,50,798,'虚构测试资料    ·    不用于采购决策',10,grey)
    put(p,472,798,'P  %03d'%len(d),11,teal)
    return p
def raster(d,p):
    pix=p.get_pixmap(matrix=fitz.Matrix(2.5,2.5),colorspace=fitz.csGRAY)
    d.delete_page(-1);q=d.new_page(width=596,height=842)
    q.insert_image(q.rect,stream=pix.tobytes("png"))
def save(d,path):
    d.save(path,garbage=4,deflate=True); d.close()
def build(case):
    west=case=='west'
    project=('西区培训中心' if west else '东区会议中心')+'音视频改造'
    path=ROOT/'cases'/case;path.mkdir(exist_ok=True,parents=True)
    order=list(range(1,25))
    if west:order=order[8:]+order[:8]
    revised={3:18 if west else 20,7:48 if west else 36,21:60 if not west else 75}
    if not west:revised[7]=42
    d=fitz.open()
    for k,i in enumerate(order):
        title,op,val,unit,method=REQ[i-1]
        code='R%02d'%i
        topic=['需求背景','核验范围','有效指标','交付凭证','复核办法']
        active=(i*3+int(west))%5
        topic[active],topic[2]=topic[2],topic[active]
        for idx,name in enumerate(topic):
            p=page(d,project,f'{k+1:02d}    {title}  /  {name}',f'技术需求书    ·    记录 {code}    ·    分册页 {idx+1} / 5')
            put(p,50,205,'判定依据' if idx==active else '工作说明',15,teal)
            line='有效指标    '+code+'    '+op+'    '+str(val)+'    '+unit if idx==active else {
             '需求背景':f'现有系统的{title}需结合会场布局重新确认。供货人应区分新增设备、利旧设备以及服务承诺，交付时按同一口径复核。',
             '核验范围':f'对于{title}，只核验本次项目实际交付的配置。报价中的可选配件和延保意向应单列，暂不并入正式承诺。',
             '交付凭证':f'交付记录须标明{title}及对应的地点、工单号、责任人和见证人。补充记录与原件同时保留，不得只提供修改后的结论。',
             '复核办法':f'若{title}的技术响应与报价清单不一致，应并列保存两处原文，要求供货方说明差异。复核前暂不下结论。'}[name]
            if idx==active:put(p,50,260,line,19)
            else:para(p,50,246,line)
            put(p,50,339,'现场核验',15,teal);para(p,50,378,method+'。保存原始记录，并将核验结果回填至'+code+'。')
            put(p,50,461,'归档与例外',15,teal)
            para(p,50,499,'历史测算值为 '+str(val+5)+' '+unit+'，仅作测算背景，不作为合格线。正式变更以配套澄清单为准。缺失凭证应列入待补证清单，不得用供应商自评代替。')
            put(p,50,620,'资料索引',15,teal);para(p,50,657,f'本章对应技术响应表 {code}。计量单位为{unit}。比较符号 GE 表示不低于，LE 表示不超过。按原件页码回查。')
            if idx==active and i in [3,4,7,10,13,16,19,22]:raster(d,p)
    save(d,path/'requirements.pdf')
    d=fitz.open();p=page(d,project,'技术澄清单   /   第 1 号','本页所列替换原条款的门槛，其他条款不变。')
    for j,(i,val) in enumerate(revised.items()):
        name,op,old,u,_=REQ[i-1]; y=230+160*j
        put(p,50,y,f'修订指标    R{i:02d}    {op}    {val}    {u}',17,teal)
        para(p,50,y+41,f'{name}原值 {old} {u}。请重新核对两家响应及验收安排，保留修订前后的依据。')
    save(d,path/'amendment.pdf')
    problems=({0:{3:21,7:36,12:50,19:None},1:{8:80,10:158,16:None,21:85}} if west else
              {0:{3:25,7:36,14:None},1:{8:90,10:None,21:75,23:60}})
    for bidder in range(2):
        d=fitz.open(); vendor=['甲方供应商','乙方供应商'][bidder]
        for i in (list(reversed(order)) if bidder else order):
            name,op,v,u,method=REQ[i-1]
            amount=problems[bidder].get(i,revised.get(i,v)+(1 if op=='GE' else -1)*(i%3))
            p=page(d,project,('供应商甲' if bidder==0 else '供应商乙')+'    /    '+name,'技术响应册   ·   逐条核对数值与交付凭证')
            put(p,50,238,'承诺值    R%02d    %s    %s'%(i,str(amount) if amount is not None else '待补',u),19,teal)
            put(p,50,327,'自评意见',15,teal);para(p,50,366,'本项满足招标要求，详细安排以交接时的确认单为准。')
            put(p,50,470,'验收配合',15,teal);para(p,50,509,method+'。我方将安排专人配合现场验收并提交对应的工作记录。')
            if i in [3,8]:raster(d,p)
        save(d,path/('B.pdf' if bidder else 'A.pdf'))
    wb=Workbook();wb.remove(wb.active)
    for j,s in enumerate(['A','B']):
        ws=wb.create_sheet(s)
        ws.append(['项目','数量','含税单价（元）','行小计（元）'])
        rows=[('终端',36,4200),('显示系统',2,68000),('摄像机',4,8500),('扩声组件',12,1990),('会议服务',1,18600),('培训',6,1600)]
        su=0
        for k,(t,n,rate) in enumerate(rows):
            rate+=40*j+15*west
            su+=n*rate;ws.append([t,n,rate,n*rate])
        bump=(1250 if j==1 and not west else -860 if west and j==0 else 0)
        ws.append(['申报总额',None,None,su+bump])
        for r in (1,8):
            for c in ws[r]:
                c.fill=PatternFill('solid',fgColor='0C3557' if r==1 else '007878');c.font=Font(color='FFFFFF',bold=True)
        for i in range(4):ws.column_dimensions[get_column_letter(i+1)].width=22
        for r in range(1,9):ws.row_dimensions[r].height=26
        ws.freeze_panes="A2"
    wb.save(path/'quotes.xlsx')
if __name__=='__main__':
    for case in ('east','west'):build(case)
