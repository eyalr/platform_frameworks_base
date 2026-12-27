#!/usr/bin/env python3
"""Verify pinned Android sources and run their exact cursor methods on a bounded queue."""
from pathlib import Path
import hashlib
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
FILES = {
    "core/java/android/widget/Editor.java": "c886e3b38255df066bdf3c0fb9deca083b5a3ec4",
    "core/tests/coretests/src/android/widget/TextViewTest.java": "01a50d17cbbd0fe1d4db172b2fb7dd1ad5296a83",
    "core/java/android/os/Handler.java": "3f7741d537e01dbfe6432d144f9a0e3840b6eb37",
    "core/java/android/view/ViewConfiguration.java": "ba83e3f6a729bc96e066774289171fa0418af2a0",
    "core/res/res/values/integers.xml": "eb92c941167ebb0b9d22ba7dc07d10c42e15f03c",
    "core/res/res/values/arrays.xml": "218b628f7caac4ab2f37d6fff5ea9a92d856b914",
}

def blob(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()

def member(java,prefix):
    start=java.index("    "+prefix)
    return java[start:java.index("\n    }\n",start)+6]

def editor(text,name):
    parts=("private boolean isCursorVisible()", "public boolean shouldRenderCursor()",
           "private boolean shouldBlink()", "void makeBlink()", "public boolean isBlinking()",
           "private class Blink implements Runnable", "private void suspendBlink()",
           "private void resumeBlink()", "void onScreenStateChanged(",
           "public void setTextCursorBlinkIntervalMs(")
    return "static final class "+name+" extends Editor {\nprivate Blink mBlink;\n"+"\n".join(member(text,p) for p in parts)+"\n}"

source=Path(sys.argv[1])
patch=HERE/"stop-solid-cursor-blink-loop.patch"
with tempfile.TemporaryDirectory(prefix="editor-cursor-") as temp:
    root=Path(temp)
    data={}
    for path,expected in FILES.items():
        file=source/path
        if not file.exists():
            file=source/Path(path).name
        bytes_=file.read_bytes()
        if blob(bytes_)!=expected:
            raise ValueError(f"Unpinned source: {file}")
        data[file.name]=bytes_.decode()
        if file.name in ("Editor.java","TextViewTest.java"):
            target=root/path
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(bytes_)
    subprocess.run(["git","apply","--check",str(patch)],cwd=root,check=True)
    subprocess.run(["git","apply",str(patch)],cwd=root,check=True)
    for path,before in list(FILES.items())[:2]:
        expected=re.search(r"^index "+before+r"\.\.([0-9a-f]{40}) ",patch.read_text(),re.M).group(1)
        assert blob((root/path).read_bytes())==expected
    integers=ET.fromstring(data["integers.xml"])
    arrays=ET.fromstring(data["arrays.xml"])
    default=integers.find("./integer[@name='def_accessibility_text_cursor_blink_interval_ms']").text
    solid=integers.find("./integer[@name='no_blink_accessibility_text_cursor_blink_interval_ms']").text
    minimum=arrays.find("./integer-array[@name='accessibility_text_cursor_blink_intervals']/item").text
    patched=(root/next(iter(FILES))).read_text()
    code=(HERE/"CursorReplay.java.in").read_text()
    code=(code.replace("/* STOCK */",editor(data["Editor.java"],"Stock"))
          .replace("/* PATCHED */",editor(patched,"Patched"))
          .replace("/* HANDLER */","\n".join(member(data["Handler.java"],x) for x in
                   ("public final boolean postDelayed(@NonNull Runnable r, long delayMillis)",
                    "public final boolean sendMessageDelayed(@NonNull Message msg, long delayMillis)")))
          .replace("/* SETTINGS */",member(data["ViewConfiguration.java"],"public int getTextCursorBlinkIntervalMillis()"))
          .replace("DEFAULT_RESOURCE",default).replace("SOLID_RESOURCE",solid).replace("MIN_RESOURCE",minimum))
    harness=root/"CursorReplay.java"
    harness.write_text(code)
    subprocess.run(["java",str(harness)],check=True)
