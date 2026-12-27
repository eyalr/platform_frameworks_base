#!/usr/bin/env python3
"""Replay pinned Android fade methods, plus two rejected short-circuits."""
from pathlib import Path
import hashlib
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BLOBS = {
    "View.java": "4e910b69d1be763d9a990a62428a9b868d748860",
    "ScrollBarDrawable.java": "56bb1f12c495fa36adc4c4ea5e496c93e44032c1",
    "Drawable.java": "25fbcb376f46ef34ca03c6358c6370759d23d76c",
    "ViewConfiguration.java": "ba83e3f6a729bc96e066774289171fa0418af2a0",
    "RoundScrollbarRenderer.java": "992551cba866414d919612dc8f1cc0fa019cc9ed",
}

def read(path):
    data=path.read_bytes()
    actual=hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()
    if actual!=BLOBS[path.name]:
        raise ValueError(f"Unexpected pinned source blob for {path}: {actual}")
    return data.decode()

def method(java,prefix):
    start=java.index("    "+prefix)
    return java[start:java.index("\n    }\n",start)+6]

view=read(Path(sys.argv[1]))
folder=Path(sys.argv[2])
scroll=read(folder/"ScrollBarDrawable.java")
drawable=read(folder/"Drawable.java")
config=read(folder/"ViewConfiguration.java")
round=read(folder/"RoundScrollbarRenderer.java")
on_draw=method(view,"protected final void onDrawScrollBars(")
no_explicit=on_draw.replace("onDrawScrollBars(","drawWithoutExplicitRepeat(",1)
no_explicit=no_explicit.replace("if (invalidate) {","if (false) {")
template=(HERE/"ScrollFadeProbe.java.in").read_text()
code=(template.replace("/* DRAWABLE */",method(drawable,"public void invalidateSelf()"))
      .replace("/* VIEW */","\n".join((on_draw,no_explicit,
            method(view,"public @Nullable Drawable getVerticalScrollbarThumbDrawable()"),
            method(view,"public void invalidateDrawable(@NonNull Drawable drawable)"),
            method(view,"protected boolean verifyDrawable(@NonNull Drawable who)"))))
      .replace("/* SCROLL */","\n".join(method(scroll,name) for name in
            ("public void draw(","public void setAlpha(","public int getAlpha()",
             "public void setParameters(","public void invalidateDrawable(",
             "public void setVerticalThumbDrawable(","public @Nullable Drawable getVerticalThumbDrawable()",
             "private void propagateCurrentState(")))
      .replace("/* ROUND */",method(round,"private float computeScrollExtent("))
      .replace("/* CONFIG */",method(config,"public static int getScrollBarFadeDuration()")))
with tempfile.TemporaryDirectory(prefix="scroll-fade-probe-") as tmp:
    java=Path(tmp)/"ScrollFadeProbe.java"
    java.write_text(code)
    subprocess.run(["java",str(java)],check=True)
