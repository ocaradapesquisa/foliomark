"""Layout and printed folio heuristics adapted from user-supplied pdf_para_md.py."""
import re
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
import statistics
from numeral_tools import roman_value,to_roman

import pymupdf

PALAVRA = r"[^\W\d_]+"


class Pagina:
    """Palavras de uma pagina, agrupadas em linhas de cima para baixo."""

    def __init__(self, pagina):
        self.larg, self.alt = pagina.rect.width, pagina.rect.height
        grupos = []
        for w in sorted(pagina.get_text("words"), key=lambda w: w[1] + w[3]):
            meio = (w[1] + w[3]) / 2
            if grupos and abs(grupos[-1][0] - meio) < (w[3] - w[1]) * 0.5:
                grupos[-1][1].append(w)
            else:
                grupos.append((meio, [w]))
        self.linhas = [sorted(g[1]) for g in grupos]
        self.textos = [" ".join(w[4] for w in l) for l in self.linhas]
        self.topo = bool(self.linhas) and self.linhas[0][0][1] < self.alt * 0.12
        self.base = bool(self.linhas) and self.linhas[-1][0][3] > self.alt * 0.85
        self.protected_titles=opening_titles(self)

    def coluna(self, fora):
        """Posicao do vao central, se a pagina tiver duas colunas."""
        corpo = [w for k, l in enumerate(self.linhas) if k not in fora for w in l]
        if len(corpo) < 60:
            return None
        n_linhas = len({round(w[1] / 4) for w in corpo})
        melhor = None
        for passo in range(36, 65):
            x = self.larg * passo / 100
            cruzam = sum(w[0] < x - 1 and w[2] > x + 1 for w in corpo)
            esq = sum(w[2] <= x + 1 for w in corpo)
            if min(esq, len(corpo) - esq) > len(corpo) * 0.2 and (melhor is None or cruzam < melhor[0]):
                melhor = (cruzam, x)
        if melhor is None or melhor[0] > max(1, n_linhas * 0.04):
            return None
        # centro do vao, para nao cortar letras
        x = melhor[1]
        esq = sorted(w[2] for w in corpo if (w[0] + w[2]) / 2 < x)
        dir_ = sorted(w[0] for w in corpo if (w[0] + w[2]) / 2 >= x)
        return (esq[int(len(esq) * 0.99)] + dir_[int(len(dir_) * 0.01)]) / 2


def sem_numero(linha):
    return re.sub(r"^\d{1,4}\s+|\s+\d{1,4}$", "", linha).strip()


def parecido(a, b):
    a, b = (re.sub(r"\W+", "", x).lower() for x in (a, b))
    return min(len(a), len(b)) >= 6 and SequenceMatcher(None, a, b).ratio() >= 0.75


def so_numero(linha):
    junto = re.sub(r"[\s\-–—]", "", linha)
    return junto if re.fullmatch(r"\d{1,4}", junto) else None


def candidatos(p):
    """Numeros isolados, ou nas pontas do cabecalho e do rodape."""
    achados = []
    for linha in p.textos[-1:] + p.textos[:1]:
        if so_numero(linha):
            achados.append(int(so_numero(linha)))
        elif len(linha) < 90:
            achados += [int(n) for n in re.findall(r"^\d{1,4}(?=\s)|(?<=\s)\d{1,4}$", linha)]
    return achados


def roman_candidates(p):
    """Recognize canonical Roman labels isolated in a physical margin, or
    separated horizontally from a running title. Reject chapter designators."""
    result=[]
    for j,margin in ((0,p.topo),(len(p.linhas)-1,p.base)):
        if not margin or j<0:continue
        ws=p.linhas[j]; t=p.textos[j].strip()
        value=roman_value(t)
        if value is not None and len(ws)==1:
            result.append((value,True));continue
        if len(ws)<2 or len(t)>115:continue
        for side in (0,-1):
            w=ws[side]; label=roman_value(w[4])
            if label is None:continue
            rest=ws[1:] if side==0 else ws[:-1]
            title=" ".join(x[4] for x in rest)
            if not re.search(r"[^\W\d_]{3,}",title) or re.search(r"\b(?:chapter|section|part|cap[ií]tulo|se[cç][aã]o|book|volume)\s*$",title,re.I):continue
            gap=rest[0][0]-w[2] if side==0 else w[0]-rest[-1][2]
            outer=w[0]<p.larg*.32 if side==0 else w[2]>p.larg*.68
            known_heading=bool(re.search(r"(?i)\b(?:preface|contents|editor|editions|illustrations|introduction|bibliograph\w*)\b",title))
            separated=gap>=max(p.larg*.012,(w[3]-w[1])*.60)
            # Some OCR layers compress the whitespace between a folio and
            # a conventional running head. Sequence agreement is still
            # required; this candidate alone can never be a direct reading.
            if outer and (separated or known_heading and gap>=0):result.append((label,False))
    return list(dict.fromkeys(result))

def roman_sequence(pages):
    candidates=[roman_candidates(p) for p in pages]
    offsets=[{value-i for value,_ in c} for i,c in enumerate(candidates,1)]
    read=[]
    for k,options in enumerate(offsets):
        votes={d:sum(d in offsets[j] for j in range(max(0,k-6),min(len(pages),k+7)) if j!=k) for d in options}
        supported=[d for d,n in votes.items() if n>=1]
        supported.sort(key=lambda d:votes[d],reverse=True)
        read.append(supported[0] if supported and (len(supported)==1 or votes[supported[0]]>votes[supported[1]]) else None)
    output=[]
    for i,p in enumerate(pages):
        if read[i] is not None:
            output.append((to_roman(i+1+read[i]),"lido"));continue
        # Infer only a short bounded gap, never extrapolate into front matter,
        # blank pages, or a differently numbered section.
        before=next((read[j] for j in range(i-1,max(-1,i-4),-1) if read[j] is not None),None)
        after=next((read[j] for j in range(i+1,min(len(pages),i+4)) if read[j] is not None),None)
        if before is not None and before==after and not offsets[i] and p.linhas and to_roman(i+1+before):
            output.append((to_roman(i+1+before),"deduzido"))
        elif len(candidates[i])==1 and candidates[i][0][1]:
            output.append((to_roman(candidates[i][0][0]),"isolado"))
        else:output.append((None,"ausente"))
    return output

def numerar(paginas, com_cabecalho):
    """Return label and evidence. Arabic and Roman sequences are independent."""
    roman=roman_sequence(paginas)
    difs = [{n - i for n in candidatos(p) if n>0} for i, p in enumerate(paginas, 1)]
    total = Counter(d for s in difs for d in s)
    certo = []
    for s in difs:
        bons = [d for d in s if total[d] >= 2]
        bons.sort(key=lambda d: total[d],reverse=True)
        certo.append(bons[0] if bons and (len(bons)==1 or total[bons[0]]>total[bons[1]]) else None)
    saida = []
    for k, p in enumerate(paginas):
        antes = next((d for d in reversed(certo[:k]) if d is not None), None)
        depois = next((d for d in certo[k + 1:] if d is not None), None)
        unica = antes if depois is None else depois if antes is None else None
        rlabel,rorigin=roman[k]
        if certo[k] is not None and rorigin=="lido":
            saida.append((None,"ausente"))  # conflicting numbering evidence
        elif certo[k] is not None:
            saida.append((str(k + 1 + certo[k]), "lido"))
        elif rlabel and rorigin in ("lido","deduzido"):
            saida.append((rlabel,rorigin))
        elif antes is not None and antes == depois and k+1+antes>0:
            saida.append((str(k + 1 + antes), "deduzido"))
        elif unica is not None and com_cabecalho[k] and k + 1 + unica > 0:
            saida.append((str(k + 1 + unica), "ponta"))
        elif rlabel:
            saida.append((rlabel,rorigin))
        elif not any(d is not None for d in certo) and p.textos and so_numero(p.textos[-1]) and int(so_numero(p.textos[-1]))>0:
            saida.append((so_numero(p.textos[-1]), "isolado"))
        else:
            saida.append((None, "ausente"))
    return saida

def opening_titles(p):
    """Protect actual opening headings using size/spacing, not repeated text
    alone. A same-size running head with a folio is not a chapter title."""
    if len(p.linhas)<3:return set()
    heights=[w[3]-w[1] for row in p.linhas[2:] for w in row if w[3]>w[1]]
    if not heights:return set()
    body=statistics.median(heights); result=set()
    for j,row in enumerate(p.linhas[:3]):
        text=p.textos[j].strip(); a=min(w[0] for w in row);b=max(w[2] for w in row)
        y=min(w[1] for w in row);z=max(w[3] for w in row)
        if y>p.alt*.24 or not 2<=len(text.split())<=16 and not re.fullmatch(r"(?i)(contents|introduction|bibliography|preface|conclusion)\.?",text):break
        letters=[c for c in text if c.isalpha()]
        if len(letters)<5:break
        center=abs((a+b)/2-p.larg/2)<p.larg*.13
        height=statistics.median(w[3]-w[1] for w in row)
        following=p.linhas[j+1] if j+1<len(p.linhas) else []
        gap=min((w[1] for w in following),default=z)-z
        # A separate numeral at the edge is typical running furniture.
        attached=len(row)>1 and any(roman_value(row[k][4]) is not None or row[k][4].isdecimal() for k in (0,-1))
        named=bool(re.match(r"(?i)^(?:contents|introduction|note by the editor|preface(?: to .+)?|list of [ei]llustrations|bibliography|editions [o0]f|the two babylons|conclusion)\.?$",text))
        uppercase=sum(c.isupper() for c in letters)/len(letters)>=.80
        if center and (height>=body*1.24 and (uppercase or named)
                       or named and not attached and (gap>=body*.65 or height>=body*1.12)):
            result.add(j)
        else:break
    return result

def restore_opening_titles(text,p):
    # Only restore source text with strong opening-heading evidence, and do
    # not duplicate a title already present as plain text or Markdown.
    def compact(t):return re.sub(r"[^\w]+","",re.sub(r"<[^>]+>","",t).casefold())
    normalized=compact(text);missing=[]
    for j in sorted(p.protected_titles):
        value=p.textos[j].strip();k=compact(value)
        if k and k not in normalized:
            missing.append("## "+value.replace("|",r"\|"));normalized+=k
    return "\n\n".join(missing+[text]) if missing else text,len(missing)


def hifens_duvidosos(p, texto, vocabulario):
    """Palavras quebradas na linha que talvez tenham hifen de verdade."""
    achados = []
    pontas = [w for l in p.linhas for w in l if re.search(rf"{PALAVRA}[-\u00ad]$", w[4])]
    for w in pontas:
        ini = re.search(PALAVRA + r"(?=[-\u00ad]$)", w[4])[0]
        for m in re.finditer(rf"\b{re.escape(ini)}({PALAVRA})", texto):
            fim = m[1]
            composto = f"{ini}-{fim}".lower() in vocabulario
            prefixo = ini.lower() in {"self", "well", "ill", "half", "non", "bem", "recém", "pós", "pré", "ex", "vice"}
            pronome = fim.lower() in {"se", "lhe", "lhes", "lo", "la", "los", "las"} and len(ini) > 2
            if (composto or prefixo or pronome) and m[0] not in achados:
                achados.append(m[0])
    return achados


def apagar(pagina, areas):
    for a in areas:
        pagina.add_redact_annot(a, fill=False)
    if areas:
        pagina.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)


def miolo(palavras):
    """Faixa central das palavras: apaga a linha sem tocar nas vizinhas."""
    return [pymupdf.Rect(w[0], w[1] + (w[3] - w[1]) * 0.4, w[2], w[1] + (w[3] - w[1]) * 0.6) for w in palavras]



def edge_candidates(p):
    """Only examine words in the physical page margins."""
    if not p.linhas:
        return []
    indexes=[]
    if p.topo:
        indexes.append(0)
    if p.base and len(p.linhas)>1:
        indexes.append(len(p.linhas)-1)
    nums=[]
    for j in indexes:
        t=p.textos[j]
        single=so_numero(t)
        if single:
            nums.append(int(single))
        elif len(t)<90:
            nums.extend(int(x) for x in re.findall(r"^\d{1,4}(?=\s)|(?<=\s)\d{1,4}$",t))
    return nums

# The original numbering routine calls candidatos. Restrict it to physical margins.
candidatos=edge_candidates

def repeated_edges(pages, bottom=False):
    candidates={}
    for k,p in enumerate(pages):
        if not p.linhas or not (p.base if bottom else p.topo):
            continue
        value=sem_numero(p.textos[-1 if bottom else 0])
        if 6<=len(value)<110 and re.search(PALAVRA,value):
            candidates[k]=value
    return [k in candidates and any(j!=k and j in candidates and parecido(candidates[k],candidates[j])
                                   for j in range(max(0,k-40),min(len(pages),k+41)))
            for k in range(len(pages))]

def analyze_layout(doc):
    pages=[Pagina(p) for p in doc]
    headers=repeated_edges(pages)
    footers=repeated_edges(pages,True)
    folios=numerar(pages,headers)
    # For isolated numeric folio, do not infer from a body line away from margin.
    for i,(label,origin) in enumerate(folios):
        p=pages[i]
        if origin=="isolado" and not (p.base or (label and not label.isdecimal() and p.topo)):
            folios[i]=(None,"ausente")
        if origin=="lido" and label and not label.isdecimal() and not (p.base or p.topo):
            folios[i]=(None,"ausente")
    return pages,headers,footers,folios

def edge_plan(p, repeated_header, repeated_footer, folio):
    """Return sets of line indices. Unconfirmed short body text is not removed."""
    top=set();bottom=set()
    if not p.linhas:return top,bottom
    if repeated_header and 0 not in p.protected_titles:top.add(0)
    if repeated_footer:bottom.add(len(p.linhas)-1)
    label,origin=folio
    for j,in_margin,group in [(0,p.topo,top),(len(p.linhas)-1,p.base,bottom)]:
        if not in_margin:continue
        t=re.sub(r"[\s\-–—]","",p.textos[j]).lower()
        if label and t==label.lower() and j not in p.protected_titles:
            group.add(j)
        # OCR-damaged a short isolated folio at the edge, with corroborated sequence
        elif (j>0 and p.base and repeated_header and origin in ("deduzido","ponta")
              and label and label.isdecimal() and len(t)<=4 and len(p.linhas[j])==1
              and t and all(c.lower() in "0123456789ilsozb" for c in t)
              and p.linhas[j][0][1] > p.alt*.92):
            bottom.add(j)
    return top,bottom

def safe_gutter(p,ignored):
    """Use the supplied gap heuristic, choosing a nearby boundary that cuts no word."""
    x=p.coluna(ignored)
    if x is None:return None
    words=[w for j,line in enumerate(p.linhas) if j not in ignored for w in line]
    for delta in [0]+[sign*k*.5 for k in range(1,17) for sign in (-1,1)]:
        cut=x+delta
        if any(w[0]+.15<cut<w[2]-.15 for w in words):continue
        if min(sum(w[2]<=cut+.15 for w in words),sum(w[0]>=cut-.15 for w in words))<len(words)*.20:continue
        return cut
    return None
