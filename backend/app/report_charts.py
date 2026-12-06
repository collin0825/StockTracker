"""Export a local PNG from the report's immutable evidence, without external chart services."""
from io import BytesIO
from pathlib import Path
import threading
import matplotlib
matplotlib.use('Agg')
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.font_manager import FontProperties
from matplotlib.ticker import FuncFormatter

LOCK=threading.Lock()
FONT=FontProperties(fname=str(Path(__file__).parent/'assets'/'NotoSansTC.ttf'))
RED='#ff7289';GREEN='#39dda8';CYAN='#66dbff';FG='#dce7f6';BG='#0b1018';GRID='#273244'


def render_chart(report):
    charts=report.evidence.get('charts') or {}
    if not charts:raise ValueError('這份舊報告尚無圖表快照，請產生新版報告')
    with LOCK:
        watch=charts.get('watchlist',[]);candidates=charts.get('strategy_candidates',[]);rows=3 if watch or candidates else 2
        fig=Figure(figsize=(16,6.3*rows),dpi=110,facecolor=BG);FigureCanvasAgg(fig)
        axes=fig.subplots(rows,2);flat=list(axes.flat)
        for ax in flat:
            ax.set_facecolor('#101823');ax.tick_params(colors=FG,labelsize=9)
            ax.grid(axis='x',color=GRID,alpha=.45);ax.set_axisbelow(True)
            for spine in ax.spines.values():spine.set_color(GRID)
        def title(ax,text):ax.set_title(text,fontproperties=FONT,color=FG,loc='left',pad=17)
        def empty(ax,text):ax.text(.5,.5,text,transform=ax.transAxes,ha='center',fontproperties=FONT,color=FG)
        index=charts.get('index',[]);ax=flat[0];title(ax,'台股加權指數｜報告截止前已入庫收盤')
        if index:
            ax.plot(range(len(index)),[b['close'] for b in index],color=CYAN,lw=2)
            ticks=sorted(set([0,len(index)//2,len(index)-1]));ax.set_xticks(ticks,[index[i]['date'] for i in ticks])
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v,p:f'{v:,.0f}'))
        else:empty(ax,'尚無指數行情')
        sectors=charts.get('sectors',[])
        def horizontal(ax,items,field,scale=1,percent=False):
            if not items:empty(ax,'同日有效資料尚未到齊');return
            vals=[x[field]/scale for x in items];ax.barh(range(len(items)),vals,color=[RED if v>=0 else GREEN for v in vals],height=.62)
            ax.set_yticks(range(len(items)),[x['industry'] for x in items],fontproperties=FONT);ax.invert_yaxis();ax.axvline(0,color=FG,lw=.6)
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v,p:f'{v:.1f}'+('%' if percent else '')))
        changes=sorted([x for x in sectors if x.get('change') is not None],key=lambda x:x['change'],reverse=True)
        mixed=changes[:4]+[x for x in changes[-4:] if x not in changes[:4]]
        title(flat[1],'產業強弱｜普通股等權平均，非產業指數（%）');horizontal(flat[1],mixed,'change',.01,True)
        active=sorted([x for x in sectors if x.get('turnover_twd') is not None],key=lambda x:x['turnover_twd'],reverse=True)[:8]
        title(flat[2],'產業成交額｜交易熱度，非淨流入（億元）');horizontal(flat[2],active,'turnover_twd',1e8)
        flows=sorted([x for x in sectors if x.get('institutional_net_estimate_twd') is not None],key=lambda x:abs(x['institutional_net_estimate_twd']),reverse=True)[:8]
        title(flat[3],'法人方向估算｜淨股數 × 同日收盤價（億元）');horizontal(flat[3],flows,'institutional_net_estimate_twd',1e8)
        if watch:
            ax=flat[4];title(ax,'我的前四檔自選｜各檔期初 = 100，原始價格未還原')
            for stock,color in zip(watch,[CYAN,'#ffd166','#b899ff','#ff9d5c']):
                bars=stock['bars']
                if bars:ax.plot(range(len(bars)),[b['close']/bars[0]['close']*100 for b in bars],label=stock['name'],color=color,lw=1.8)
            ax.legend(prop=FONT,facecolor='#101823',labelcolor=FG,edgecolor=GRID)
            flat[5].axis('off');flat[5].text(.03,.65,'自選與整體產業分開觀察\n資料不足保留空值\n本圖非即時報價、非含息績效',fontproperties=FONT,color=FG,linespacing=2)
        if candidates:
            if not watch:flat[4].axis('off');flat[4].text(.05,.5,'版本策略候選\n詳細規則與缺漏見報告',fontproperties=FONT,color=FG)
            flat[5].clear();flat[5].set_facecolor('#101823');flat[5].axis('on');flat[5].tick_params(colors=FG,labelsize=9);title(flat[5],'策略候選｜明列規則加權分，非勝率');horizontal(flat[5],candidates,'score');flat[5].set_xlim(0,100)
        fig.suptitle(report.title+'｜研究圖表',fontproperties=FONT,color=FG,x=.055,ha='left',y=.98,fontsize=21)
        sessions=report.evidence.get('market_analysis',{}).get('sessions',{})
        footer='資料日：'+' / '.join(k+' '+v for k,v in sessions.items())+'　｜來源與涵蓋率見報告；不以缺值當作零。'
        fig.text(.055,.023,footer,fontproperties=FONT,color='#9caec6',fontsize=10)
        fig.subplots_adjust(left=.13,right=.965,top=.925,bottom=.09,hspace=.38,wspace=.48)
        buffer=BytesIO();fig.savefig(buffer,format='png',facecolor=BG);fig.clear()
        return buffer.getvalue()
