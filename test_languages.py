"""Tests for local installed-model resolution (no model downloads)."""
from ocr_languages import parse_languages,resolve_languages,auto_models

def run():
    models=parse_languages('List of available languages in "tessdata" (6):\npor\neng\nfra\nscript/Latin\nosd\nequ\n')
    assert models==["por","eng","fra","script/Latin"]
    assert resolve_languages("Auto",models)==("eng+por+fra","auto")
    assert resolve_languages("fra+eng+por",models)==("fra+eng+por","manual")
    assert resolve_languages("fra, por eng fra",models)==("fra+por+eng","manual")
    assert resolve_languages("script/Latin",models)==("script/Latin","manual")
    assert auto_models(["script/Latin"])==["script/Latin"]
    assert resolve_languages("Auto",["eng"])==("eng","auto")
    for invalid in ("eng+deu","osd","", "a/b","equ"):
        try:resolve_languages(invalid,models)
        except ValueError:pass
        else:raise AssertionError(invalid)
    print("OK: auto multilingual, explicit multi-select, missing model rejection, script and auxiliary model handling.")
if __name__=="__main__":run()
