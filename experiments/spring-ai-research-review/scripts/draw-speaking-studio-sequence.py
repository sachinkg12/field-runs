#!/usr/bin/env python3
"""Draw an editable sequence figure in the style of the supplied reference.

Only writes diagram artifacts. It does not execute or change the application.
"""
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/images"
W, H = 1920, 2000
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
             '<title id="title">Speaking Studio: from a research direction to an approved proposal</title>',
             '<desc id="desc">Conceptual sequence of the implemented web-discovery and A2A workflow. Technical and audience reviewers run in parallel. Human idea approval precedes proposal generation. Request changes requires explicit continuation. Source matching is distinct from semantic support.</desc>',
             '<defs>']
    for key, (_, _, _, stroke) in ACTORS.items():
        parts.append(f'<marker id="arrow-{key}" markerUnits="userSpaceOnUse" markerWidth="16" markerHeight="16" refX="13" refY="8" orient="auto"><path d="M1 1 L14 8 L1 15 L5 8Z" fill="{stroke}" stroke="{stroke}" stroke-linejoin="round"/></marker>')
    parts += ['</defs>', '<style>text{font-family:Arial,sans-serif;fill:#202a38;font-size:24px}.lane{font-size:23px;font-weight:bold}.small{font-size:21px}.minor{font-size:20px}.title{font-size:36px;font-weight:bold}</style>',
              f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
              '<text x="30" y="46" class="title">Speaking Studio</text>',
              '<text x="30" y="82" class="small">Research direction → proposed ideas → reviewed conference proposal</text>',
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

    message('ui','studio',303,['Research direction: MCP'])
    note(334,322,555,['Public web search → original page text → ideas'])
    mermaid.append('    Note over Studio: Public web search → original page text → ideas')
    message('studio','ui',432,['Suggested ideas + sources'])
    message('ui','studio',505,['Refine a selected idea','(optional)'])
    message('studio','ui',581,['Updated ideas for approval'])
    message('ui','studio',654,['Approve idea'])
    message('studio','research',726,['Research request','over A2A'])
    message('research','studio',802,['Findings + original','passages'])
    message('studio','writer',876,['Prepare the proposal'])
    message('writer','studio',945,['Draft + claim references'])

    # A conventional parallel frame: branches are concurrent, not sequential reviewers.
    parts += ['<rect x="360" y="974" width="1515" height="324" rx="17" fill="#fffdf6" fill-opacity=".88" stroke="#ceb876" stroke-width="1.5"/>',
              '<text x="386" y="1006" class="small" font-weight="bold">Parallel review · wait for both</text>',
              '<line x1="361" y1="1140" x2="1874" y2="1140" stroke="#ceb876" stroke-width="1.2" stroke-dasharray="5 6"/>']
    mermaid.append('    par Technical review')
    message('studio','technical',1066,['Check claims against evidence + limits'])
    message('technical','studio',1126,['Assessment + objections'])
    mermaid.append('    and Audience review')
    message('studio','audience',1210,['Check audience fit, scope + objectives'])
    message('audience','studio',1273,['Assessment + objections'])
    mermaid.append('    end')
    note(342,1318,1515,['Java checks: citations, reference IDs, word limit, and session duration.',
                         'When revision policy triggers, repeat research → draft → review (maximum 2 automatic revisions).'],size=22)
    mermaid += ['    Note over Studio: Java checks: citations, references, word limit, duration',
                '    opt Revision policy triggers (maximum 2 automatic revisions)',
                '        Note over Studio,Audience: Repeat research → draft → parallel review → checks',
                '    end']
    message('studio','ui',1465,['Draft, claim labels','+ review reasons'])
    message('ui','studio',1544,['Request changes'])
    message('ui','studio',1626,['Continue explicitly','+ focused edit scope'])
    note(342,1646,1515,['Repeat research → draft → review → checks with cumulative instructions.',
                         'Java preserves presentation fields outside the selected edit scope.'],size=22)
    mermaid += ['    Note over Studio,Audience: Repeat research → draft → review → checks with cumulative instructions',
                '    Note over Studio: Preserve presentation fields outside selected edit scope']
    message('studio','ui',1791,['Revised draft for','human review'])
    message('ui','studio',1862,['Approve draft'])
    # Keep final export inside lifeline area, with notes below all actors.
    message('studio','ui',1930,['Approved; export available'])
    parts += [f'<rect x="0" y="1950" width="{W}" height="50" fill="white"/>',
              '<text x="30" y="1980" class="minor">Checkpoints retain progress. Approval requires no unresolved blockers. Reviewer support remains a judgment.</text>',
              '</svg>']
    mermaid.insert(7,'    Note over Studio,Audience: Progress is checkpointed; research runs in a separate service')
    (OUT/'speaking-studio-sequence.svg').write_text('\n'.join(parts)+'\n')
    (OUT/'speaking-studio-sequence.mmd').write_text('\n'.join(mermaid)+'\n')
    print(OUT/'speaking-studio-sequence.svg')

if __name__=='__main__':main()
