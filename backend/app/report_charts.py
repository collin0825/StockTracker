"""Export a local PNG from the report's immutable evidence, without external chart services."""
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import ctypes
import gc
import matplotlib
matplotlib.use('Agg')
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.font_manager import FontProperties
from matplotlib.ticker import FuncFormatter,MaxNLocator

# One thread draws every picture and gives its memory back afterwards. Drawn in the threads of the requests, the API
# grew by 300 MB and never became smaller again.
DRAW=ThreadPoolExecutor(1,thread_name_prefix='chart')
TRIM=getattr(ctypes.CDLL(None),'malloc_trim',None)   # only glibc has it
# Noto Sans TC cut from the variable font at weight 450: matplotlib would otherwise draw its thinnest weight.
FONT=FontProperties(fname=str(Path(__file__).parent/'assets'/'NotoSansTC.ttf'))
# The colours of frontend/src/styles.css: page, card, text, muted text, lines, one-series ink, up, down, four stocks.
LOOK={'light':dict(page='#f6f6f3',card='#ffffff',text='#17171a',muted='#5f5f67',line='#e6e6df',ink='#17171a',rise='#c8203e',fall='#078470',stocks=['#1d548b','#8b511d','#6d2bca','#0893a0']),
      'dark':dict(page='#131316',card='#1e1e22',text='#f6f5f0',muted='#a9a8a2',line='#323238',ink='#ffcf2d',rise='#f0566e',fall='#17b79a',stocks=['#2278c3','#c38322','#a88cd9','#39ac9d'])}


def render_chart(report,theme='light',narrow=False):
    """narrow: one chart under the other on a page as wide as a phone, so 10 points stay readable there."""
    title,evidence=report.title,report.evidence   # read here: the database session belongs to this thread
    if not evidence.get('charts'):raise ValueError('這份舊報告尚無圖表快照，請產生新版報告')
    return DRAW.submit(draw,title,evidence,theme,narrow).result()


def draw(*what):
    try:return picture(*what)
    finally:
        gc.collect()   # the parts of a figure point at each other
        if TRIM:TRIM(0)


def picture(heading,evidence,theme,narrow):
    small=9.5 if narrow else 10
    look=LOOK[theme];FG=look['text'];GRID=look['line'];MUTED=look['muted'];charts=evidence['charts']
    watch=charts.get('watchlist',[]);candidates=charts.get('strategy_candidates',[]);rows=3 if watch or candidates else 2
    fig=Figure(figsize=(3.8,5.4*rows+.8) if narrow else (16,6.3*rows),dpi=240 if narrow else 110,facecolor=look['page']);FigureCanvasAgg(fig)
    axes=fig.subplots(rows*2,1) if narrow else fig.subplots(rows,2);flat=list(axes.flat)
    for ax in flat:
        ax.set_facecolor(look['card']);ax.tick_params(colors=MUTED,labelsize=small,length=0)
        ax.grid(axis='x',color=GRID);ax.set_axisbelow(True)
        for spine in ax.spines.values():spine.set_visible(False)
    def title(ax,text):
        label=ax.set_title(text,fontproperties=FONT,color=FG,loc='left',pad=9 if narrow else 17,fontsize=10 if narrow else 13)
        if narrow:label.set_x(-.37)
    def empty(ax,text):ax.text(.5,.5,text,transform=ax.transAxes,ha='center',fontproperties=FONT,color=FG)
    index=charts.get('index',[]);ax=flat[0];title(ax,'台股加權指數｜報告截止前已入庫收盤')
    if index:
        ax.plot(range(len(index)),[b['close'] for b in index],color=look['ink'],lw=2.4);ax.grid(axis='x',visible=False);ax.grid(axis='y',color=GRID)
        ticks=sorted(set([0,len(index)//2,len(index)-1]));ax.set_xticks(ticks,[index[i]['date'][5 if narrow else 0:] for i in ticks])
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v,p:f'{v:,.0f}'))
    else:empty(ax,'尚無指數行情')
    sectors=charts.get('sectors',[])
    # Red and green only where there is an up and a down; every bar carries its number, so colour is never alone.
    def horizontal(ax,items,field,scale=1,percent=False,moves=True):
        if not items:empty(ax,'同日有效資料尚未到齊');return
        vals=[x[field]/scale for x in items];ax.barh(range(len(items)),vals,color=[look['ink'] if not moves else look['rise'] if v>=0 else look['fall'] for v in vals],height=.55)
        ax.set_yticks(range(len(items)),[x['industry'] for x in items],fontproperties=FONT,color=FG,fontsize=8.5 if narrow else 12);ax.invert_yaxis();ax.axvline(0,color=MUTED,lw=.8)
        for i,v in enumerate(vals):ax.annotate((f'{v:+,.1f}' if moves else f'{v:,.1f}')+('%' if percent else ''),(v,i),xytext=(5 if v>=0 else -5,0),textcoords='offset points',ha='left' if v>=0 else 'right',va='center',color=FG,fontsize=small)
        ax.margins(x=.3 if narrow else .16);ax.xaxis.set_major_locator(MaxNLocator(3 if narrow else 7))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v,p:f'{v:.1f}'+('%' if percent else '')))
    changes=sorted([x for x in sectors if x.get('change') is not None],key=lambda x:x['change'],reverse=True)
    mixed=changes[:4]+[x for x in changes[-4:] if x not in changes[:4]]
    title(flat[1],'產業強弱｜普通股等權平均，非產業指數（%）');horizontal(flat[1],mixed,'change',.01,True)
    active=sorted([x for x in sectors if x.get('turnover_twd') is not None],key=lambda x:x['turnover_twd'],reverse=True)[:8]
    title(flat[2],'產業成交額｜交易熱度，非淨流入（億元）');horizontal(flat[2],active,'turnover_twd',1e8,moves=False)
    flows=sorted([x for x in sectors if x.get('institutional_net_estimate_twd') is not None],key=lambda x:abs(x['institutional_net_estimate_twd']),reverse=True)[:8]
    title(flat[3],'法人方向估算｜淨股數 × 同日收盤價（億元）');horizontal(flat[3],flows,'institutional_net_estimate_twd',1e8)
    if watch:
        ax=flat[4];title(ax,'我的前四檔自選｜各檔期初 = 100，原始價格未還原')
        for stock,color in zip(watch,look['stocks']):
            bars=stock['bars']
            if bars:ax.plot(range(len(bars)),[b['close']/bars[0]['close']*100 for b in bars],label=stock['name'],color=color,lw=2.2)
        ax.legend(prop=FONT,fontsize=small,facecolor=look['card'],labelcolor=FG,edgecolor=GRID)
        flat[5].axis('off');flat[5].text(.03,.65,'自選與整體產業分開觀察\n資料不足保留空值\n本圖非即時報價、非含息績效',fontproperties=FONT,color=FG,linespacing=2)
    if candidates:
        if not watch:flat[4].axis('off');flat[4].text(.05,.5,'版本策略候選\n詳細規則與缺漏見報告',fontproperties=FONT,color=FG)
        flat[5].clear();flat[5].set_facecolor(look['card']);flat[5].axis('on');flat[5].tick_params(colors=MUTED,labelsize=small,length=0);flat[5].grid(axis='x',color=GRID);title(flat[5],'策略候選｜明列規則加權分，非勝率');horizontal(flat[5],candidates,'score',moves=False);flat[5].set_xlim(0,115)
    fig.suptitle(heading+'｜研究圖表',fontproperties=FONT,color=FG,x=.04 if narrow else .055,ha='left',y=1-.2/(5.4*rows+.8) if narrow else .98,va='top',fontsize=12 if narrow else 21)
    sessions=evidence.get('market_analysis',{}).get('sessions',{})
    footer='資料日：'+' / '.join(k+' '+v for k,v in sessions.items())+'　｜來源與涵蓋率見報告；不以缺值當作零。'
    fig.text(.04 if narrow else .055,0.01 if narrow else .023,footer.replace('　｜','\n') if narrow else footer,fontproperties=FONT,color=MUTED,fontsize=8.5 if narrow else 11)
    fig.subplots_adjust(**dict(left=.285,right=.95,top=1-.85/(5.4*rows+.8),bottom=.75/(5.4*rows+.8),hspace=.36) if narrow else dict(left=.13,right=.965,top=.925,bottom=.09,hspace=.38,wspace=.48))
    buffer=BytesIO();fig.savefig(buffer,format='png',facecolor=look['page']);fig.clear()
    return buffer.getvalue()
