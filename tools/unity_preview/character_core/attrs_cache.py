"""Precompile UnityPy's generated attrs methods with the frozen interpreter."""
from contextlib import contextmanager
import hashlib
import re

import attr._make as make


# attrs includes a process-specific salt in each generated __hash__. Keep
# hash randomization enabled and bind the current value in the class globals.
_salt=re.compile(r"return hash\(\(\n +(-?\d+),")


@contextmanager
def templates(cache,building=False):
    original=getattr(make,"_compile_and_eval",None)
    if original is None:
        yield
        return

    def compile_methods(script,globs,locs=None,filename=""):
        match=_salt.search(script) if filename.startswith("<attrs generated methods UnityPy.classes.generated.") else None
        if match and globs is not None:
            normalized=script[:match.start(1)]+"_onion_type_salt"+script[match.end(1):]
            key=(filename,hashlib.sha256(normalized.encode()).digest())
            if building:
                cache[key]=compile(normalized,filename,"exec",dont_inherit=True)
            code=cache.get(key)
            if code is not None:
                exec(code,dict(globs,_onion_type_salt=int(match[1])),locs)
                return
        return original(script,globs,locs,filename)

    make._compile_and_eval=compile_methods
    try:
        yield
    finally:
        make._compile_and_eval=original


if __name__=="__main__":
    import marshal
    from pathlib import Path
    import sys

    cache={}
    with templates(cache,building=True):
        import UnityPy
    # This literal is bundled inside the same PyInstaller archive as the
    # dependency. Never read code from a game folder or an external cache.
    Path(sys.argv[1]).write_text("import marshal\nmethods=marshal.loads("+repr(marshal.dumps(cache))+")\n","ascii")
    print("UnityPy method templates:",len(cache))
