"""Heldout performance stays subordinate to the full search evidence."""
from common import *
from content import PANELS

def main():
    data,endpoints,authors=inputs()
    spec=PANELS['C'];fig=panel(spec['width_mm'],spec['height_mm'],'c',spec['title'])
    ax=axes_mm(fig,12,12,61,49)
    ys={f'{c}{j+1}':16-ri*5.5-j for ri,c in enumerate('KRM') for j in range(5)}
    for author,y in ys.items():
        s=endpoints[endpoints.author==author]
        if not s.empty:
            ax.plot(s.holdout_nse,[y]*len(s),lw=.65,color=LIGHT,zorder=1)
            for _,e in s.iterrows():
                color,ls,m=appearance(e.condition,e.tier)
                ax.scatter(e.holdout_nse,y,s=16,marker=m,color=color,zorder=4,edgecolors='white',linewidths=.25)
        else:
            ax.text(.78,y,'unsupported parameter',ha='center',va='center',fontsize=7,color=MUTED)
    default=json.loads((HERE/'source_data/default_holdout.json').read_text())['nse']
    ax.axvline(default,color=GREY,ls=(0,(3,2)),lw=.7,zorder=0)
    ax.set_xlim(.535,1.015);ax.set_ylim(.3,16.8)
    ax.set_yticks(list(ys.values()),list(ys.keys()));ax.tick_params(axis='y',length=0,pad=4,labelsize=6.5)
    ax.set_xticks([.6,.8,1]);ax.tick_params(axis='x',length=2.5,pad=2)
    ax.set_xlabel('Validation NSE');ax.spines['left'].set_visible(False)
    fig.text(12/76,3/70,'Dashed: compiled model defaults',fontsize=7,color=MUTED,va='center')
    from matplotlib.lines import Line2D
    hs=[Line2D([],[],color=GREY,marker='o',lw=0,ms=3.6,label='First pass'),
        Line2D([],[],color=GREY,marker='^',lw=0,ms=3.8,label='Target repair'),
        Line2D([],[],color=TEAL,marker='D',lw=0,ms=3.4,label='Unit repair')]
    fig.legend(handles=hs,loc='center',bbox_to_anchor=(42.5/76,64.2/70),ncol=3,columnspacing=1.0,
               handletextpad=.25,fontsize=6.5,frameon=False,borderaxespad=0)
    q=finish(fig,HERE/'output/panels/panel_c_holdout')
    assert not any(q[k] for k in ['text_overlaps','text_outside_page','text_spine_overlaps'])

if __name__=='__main__':main()
