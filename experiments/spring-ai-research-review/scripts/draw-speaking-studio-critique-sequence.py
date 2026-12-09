#!/usr/bin/env python3
"""Draw an editable sequence figure in the style of the supplied reference.

Only writes diagram artifacts. It does not execute or change the application.
"""
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/images"
W, H = 1920, 2350
INK = "#202a38"
ACTORS = {
    "ui": (150, ["You + React UI"], "#DDF3EC", "#147D77"),
    "studio": (475, ["Studio", "orchestrator"], "#EAE0F8", "#7954A1"),
    "research": (800, ["Research agent", "Separate A2A service"], "#FCE3D8", "#B85039"),
    "writer": (1125, ["Proposal writer"], "#DDF3EC", "#147D77"),
    "technical": (1450, ["Technical reviewer"], "#FFF0C9", "#9A6B1B"),
    "audience": (1775, ["Audience reviewer"], "#EAE0F8", "#7954A1"),
}

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="title desc">',
             '<title id="title">Speaking Studio: automated critique, revision, and human approval</title>',
             '<desc id="desc">Implemented critique flow. Reviewers issue tracked objections; research and writing revise automatically; reviewers reassess their own comments. The human receives a resolution report. The application stores per-comment reassessments; semantic judgments remain fallible.</desc>',
             '<defs>']
    for key, (_, _, _, stroke) in ACTORS.items():
        parts.append(f'<marker id="arrow-{key}" markerUnits="userSpaceOnUse" markerWidth="16" markerHeight="16" refX="13" refY="8" orient="auto"><path d="M1 1 L14 8 L1 15 L5 8Z" fill="{stroke}" stroke="{stroke}" stroke-linejoin="round"/></marker>')
    parts += ['</defs>', '<style>text{font-family:Arial,sans-serif;fill:#202a38;font-size:24px}.lane{font-size:23px;font-weight:bold}.small{font-size:21px}.minor{font-size:20px}.title{font-size:36px;font-weight:bold}</style>',
              f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
              '<text x="30" y="46" class="title">Speaking Studio</text>',
              '<text x="30" y="82" class="small">Conceptual critique flow: agents address required comments before human approval</text>',
              f'<rect x="325" y="112" width="1575" height="{H-170}" rx="25" fill="#f6f2fb" stroke="#c9bfdc" stroke-width="1.6"/>',
              '<text x="1112" y="145" text-anchor="middle" class="lane">Spring Boot services + Spring AI Agent</text>']
    for key, (x, name, fill, stroke) in ACTORS.items():
        parts += [f'<g data-actor="{key}"><rect x="{x-132}" y="166" width="264" height="76" rx="20" fill="{fill}" stroke="{stroke}" stroke-width="2.5"/>']
        top=211 if len(name)==1 else 197
        for i,line in enumerate(name):
            parts.append(f'<text x="{x}" y="{top+i*29}" text-anchor="middle" class="{"minor" if i else "lane"}">{escape(line)}</text>')
        parts += ['</g>', f'<line x1="{x}" y1="251" x2="{x}" y2="{H-60}" stroke="{stroke}" stroke-opacity=".35" stroke-width="1.7" stroke-dasharray="6 8"/>']
    mermaid=['sequenceDiagram','    participant UI as You + React UI','    participant Studio as Studio orchestrator','    participant Research as Research agent (separate A2A service)','    participant Writer as Proposal writer','    participant Technical as Technical reviewer','    participant Audience as Audience reviewer']
    aliases=dict(zip(ACTORS, ['UI','Studio','Research','Writer','Technical','Audience']))

    def label(cx,y,lines,fill,size=24):
        # Backings obscure the lifelines, as in the reference, without altering source text.
        width=max(len(s) for s in lines)*size*.52+26
        height=len(lines)*(size+3)+5
        parts.append(f'<rect x="{cx-width/2:.1f}" y="{y-height-7}" width="{width:.1f}" height="{height}" rx="10" fill="{fill}"/>')
        for i,line in enumerate(lines):
            parts.append(f'<text x="{cx}" y="{y-height+size-8+i*(size+3)}" text-anchor="middle" style="font-size:{size}px">{escape(line)}</text>')

    def message(sender,receiver,y,lines,*,mmd=True):
        x1,x2=ACTORS[sender][0],ACTORS[receiver][0]
        fill,stroke=ACTORS[sender][2:]
        label((x1+x2)/2,y,lines,fill)
        parts.extend([f'<path d="M{x1} {y} Q{(x1+x2)/2} {y+6} {x2} {y}" fill="none" stroke="{stroke}" stroke-width="3.6" stroke-linecap="round" marker-end="url(#arrow-{sender})"/>',f'<circle cx="{x1}" cy="{y}" r="3.8" fill="{stroke}"/>'])
        if mmd:mermaid.append(f'    {aliases[sender]}->>{aliases[receiver]}: '+ '<br/>'.join(lines))

    def note(x,y,width,lines,fill='#EAE0F8',stroke='#c9bfdc',size=22):
        height=len(lines)*(size+6)+20
        parts.append(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="15" fill="{fill}" stroke="{stroke}" stroke-width="1.2"/>')
        for i,line in enumerate(lines):
            parts.append(f'<text x="{x+width/2}" y="{y+size+8+i*(size+6)}" text-anchor="middle" style="font-size:{size}px">{escape(line)}</text>')

    message('ui','studio',315,['Approve idea','+ requirements'])
    message('studio','research',395,['Research request','over A2A'])
    message('research','studio',475,['Findings + original','passages'])
    message('studio','writer',550,['Prepare proposal'])
    message('writer','studio',625,['Draft + claim references'])
    parts += ['<rect x="360" y="660" width="1515" height="322" rx="17" fill="#fffdf6" fill-opacity=".9" stroke="#ceb876" stroke-width="1.5"/>',
              '<text x="386" y="692" class="small" font-weight="bold">Parallel critique · both reviewers assess the draft</text>',
              '<line x1="361" y1="826" x2="1874" y2="826" stroke="#ceb876" stroke-width="1.2" stroke-dasharray="5 6"/>']
    mermaid.append('    par Technical critique')
    message('studio','technical',750,['Check claims, passages + limitations'])
    message('technical','studio',813,['Tracked objections + requested changes'])
    mermaid.append('    and Audience critique')
    message('studio','audience',895,['Check scope, clarity + audience fit'])
    message('audience','studio',958,['Tracked objections + requested changes'])
    mermaid.append('    end')
    parts += ['<rect x="342" y="1002" width="1533" height="654" rx="18" fill="#edf7f3" fill-opacity=".94" stroke="#79a99b" stroke-width="1.8"/>',
              '<text x="365" y="1036" class="lane">Automatic critique → revision → reassessment</text>']
    mermaid.append('    loop Required objections remain, within retry budget')
    message('studio','research',1110,['Reviewer objections','+ required changes'])
    message('research','studio',1180,['Revised findings','+ evidence'])
    message('studio','writer',1245,['Revise proposal using review feedback'])
    message('writer','studio',1310,['Revised draft; fresh reviews', '+ Java checks follow'])
    parts += ['<rect x="370" y="1335" width="1480" height="264" rx="13" fill="#fffdf6" stroke="#ceb876"/>',
              '<text x="392" y="1365" class="minor" font-weight="bold">Parallel reassessment · check each prior objection against the revised draft</text>',
              '<line x1="371" y1="1469" x2="1849" y2="1469" stroke="#ceb876" stroke-dasharray="5 6"/>']
    mermaid.append('        par Technical reassessment')
    message('studio','technical',1415,['Recheck own comment IDs + current passages'])
    message('technical','studio',1460,['Resolved / still open + reason'])
    mermaid.append('        and Audience reassessment')
    message('studio','audience',1530,['Recheck own comment IDs + current content'])
    message('audience','studio',1582,['Resolved / still open + reason'])
    mermaid.append('        end')
    note(365,1604,1485,['Reconcile reviewer confirmations. Repeat while required comments remain.'],fill='#DDF3EC',stroke='#79a99b',size=21)
    mermaid += ['        Note over Studio: Reconcile reviewer confirmations', '    end']
    note(342,1676,1533,['Resolution report: reviewer → objection → change → before/after → reviewer verdict.',
                         'Required objections resolved: hand the proposal and this record to the human.'],fill='#FFF0C9',stroke='#c8a44d',size=23)
    mermaid += ['    alt Required objections resolved', '    Note over Studio: Build per-comment resolution report']
    message('studio','ui',1830,['Revised proposal','+ resolution report'])
    mermaid.append('        opt Human adds requirements')
    message('ui','studio',1915,['New requirements (optional)','+ continue'])
    note(342,1935,1533,['Run the same research → revise → parallel critique cycle with the new requirements.'],size=22)
    mermaid += ['    Note over Studio,Audience: Run the same research, revision and critique cycle for new human requirements']
    message('studio','ui',2055,['Updated proposal','+ reassessed changes'])
    mermaid.append('        end')
    message('ui','studio',2138,['Final approval'])
    message('studio','ui',2205,['Approved; export available'])
    note(342,2225,1533,['If the retry budget is exhausted: show unresolved objections and keep approval blocked.'],fill='#FCE3D8',stroke='#d5ab9b',size=21)
    parts += [f'<rect x="0" y="{H-55}" width="{W}" height="55" fill="white"/>',
              f'<text x="30" y="{H-26}" class="minor">Every revision gets fresh reviews and Java checks before comment reassessment. Unresolved required comments block approval.</text>', '</svg>']
    mermaid += ['    else Retry budget exhausted with unresolved objections', '        Studio-->>UI: Unresolved objections; approval blocked', '    end']
    (OUT/'speaking-studio-critique-sequence.svg').write_text('\n'.join(parts)+'\n')
    (OUT/'speaking-studio-critique-sequence.mmd').write_text('\n'.join(mermaid)+'\n')
    print(OUT/'speaking-studio-critique-sequence.svg')

if __name__=='__main__':main()
