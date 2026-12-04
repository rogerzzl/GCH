"""All eight eligible formulation pairs: physical timescale and calibration fit."""
from common import *
from content import PANELS
from matplotlib.lines import Line2D
from matplotlib.ticker import NullLocator

def main():
    data,endpoints,authors=inputs()
    spec=PANELS['B']; fig=panel(spec['width_mm'],spec['height_mm'],'b',spec['title'])
    ax=axes_mm(fig,14,14,84,41)
    selected=data[data.author.isin(['R1','R2','R3','R4','R5','M1','M3','M4']) & data.scored].copy()
    before=selected[selected.tier!='r4units']; after=selected[selected.tier=='r4units']
    assert len(before)==2548 and len(after)==2550 and selected.tmlt_seconds.notna().all()
    # Conditions are retained by colour; repair has a shared focal colour.
    for c in ['R','M']:
        s=before[before.condition==c]
        ax.scatter(s.tmlt_seconds,s.calibration_nse,s=2.2,color=CONDITION[c],alpha=.20,
                   edgecolors='none',zorder=1)
    ax.scatter(after.tmlt_seconds,after.calibration_nse,s=2.2,color=TEAL,alpha=.20,edgecolors='none',zorder=2)
    for _,e in endpoints[endpoints.author.isin(selected.author.unique())].iterrows():
        params=json.loads(e.best_params_json);color,ls,m=appearance(e.condition,e.tier)
        ax.scatter(params['tmlt'],e.calibration_nse,s=16,marker=m,color=color,
                   edgecolors='white',linewidths=.35,zorder=4)
    ax.set_xscale('log');ax.set_xlim(.75,3e6);ax.set_ylim(-.025,1.025)
    ax.set_xticks([1,100,10000,1000000],['1','100','10k','1M']);ax.xaxis.set_minor_locator(NullLocator())
    ax.set_yticks([0,.5,1]);ax.set_xlabel('Melting-snow albedo timescale (s)');ax.set_ylabel('Calibration NSE')
    ax.tick_params(length=2.5,pad=2)
    fig.text(14/101,59/70,'Before repair',fontsize=7,color=MUTED,va='center')
    fig.text(70/101,59/70,'After unit repair',fontsize=7,color=TEAL,va='center')
    # Colours match the author-condition row identities in panel A.
    ax.text(30,.94,'Raw docs / name only',ha='center',va='top',fontsize=7,color=MUTED)
    fig.text(14/101,1.2/70,'All eight eligible formulation pairs; 3,600× unit conversion',fontsize=7,color=MUTED,va='bottom')
    q=finish(fig,HERE/'output/panels/panel_b_timescale')
    assert not any(q[k] for k in ['text_overlaps','text_outside_page','text_spine_overlaps'])

if __name__=='__main__':main()
