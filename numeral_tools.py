"""Strict canonical Roman folios; no OCR character substitution."""
import re
_ROMAN=re.compile(r"(?=[MDCLXVI]+$)M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})",re.I)
VALUES={"I":1,"V":5,"X":10,"L":50,"C":100,"D":500,"M":1000}
def roman_value(text):
    t=text.strip().upper()
    if not _ROMAN.fullmatch(t):return None
    return sum(-VALUES[c] if i+1<len(t) and VALUES[c]<VALUES[t[i+1]] else VALUES[c] for i,c in enumerate(t))
def to_roman(n):
    if not 1<=n<=3999:return None
    result=[]
    for value,symbol in ((1000,"m"),(900,"cm"),(500,"d"),(400,"cd"),(100,"c"),(90,"xc"),(50,"l"),(40,"xl"),(10,"x"),(9,"ix"),(5,"v"),(4,"iv"),(1,"i")):
        q,n=divmod(n,value);result.append(symbol*q)
    return "".join(result)
