# Why the short-content scrollbar fade still has observable work

Stock `View.onDrawScrollBars` advances fade alpha and invalidates the scrollbar bounds on each fade pass. `ScrollBarDrawable` can decline to paint a thumb when the content fits. Those decisions are separate. This experiment found observable changes from either stopping the fade on short content or dropping the explicit redraws. It leaves the framework source unchanged.

- A retained thumb is a public `Drawable` and its alpha changes even when zero thumb pixels are drawn. With 16 ms host slots, the observed value at 80 ms was 190 on stock and 255 when the fade was suppressed.
- A drawable installed during the fade inherits the wrapper's stored alpha through `propagateCurrentState`. A late attachment also changed from 190 to 255 with suppression. Reconstructing from elapsed wall time would differ from the most recent actual draw when a frame was delayed.
- A manual invalidation after the scroll range grows paints a fading thumb under stock. Setting the fade state to OFF because the content was short earlier prevented it from appearing.
- An override of `onDrawVerticalScrollBar` can draw independently of whether stock `ScrollBarDrawable.draw` paints a thumb. Always-draw track and wearable branches impose separate rules.
- Stock `View.verifyDrawable` deliberately rejects the scrollbar wrapper's self-invalidation. Testing a subclass that captures and verifies the wrapper showed that a custom thumb can still request 16 redraws through `invalidateSelf`, even when explicit repeat invalidation is removed.

[View draw loop and hook](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/View.java#23109) · [View drawable verification](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/View.java#26860) · [Thumb alpha propagation](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/widget/ScrollBarDrawable.java#313) · [Round scrollbar extent](https://android.googlesource.com/platform/frameworks/base/+/008444ab4b0b846a884dcbe6de97d8d5cd4e7451/core/java/android/view/RoundScrollbarRenderer.java#109)

## Reproduce

Use Python 3 and JDK 21. Supply `View.java` and a directory containing `ScrollBarDrawable.java`, `Drawable.java`, `ViewConfiguration.java`, and `RoundScrollbarRenderer.java` from AOSP `008444ab4b0b846a884dcbe6de97d8d5cd4e7451`.

```sh
python3 replay.py /pinned/View.java /pinned/supporting-files > results.csv
```

The host runner verifies pinned Git blobs and executes the original View fade loop, Drawable invalidation and propagation, and scrollbar draw policy. It models the interpolation clock, layout, renderer output, and View queue. The two counterfactuals in the CSV either set the fade to OFF on non-scrollable metrics or remove its explicit redraws. The host fixture has 18 dispatched draws in the stock short-content case and no thumb drawing, which isolates the opportunity without claiming these frames are redundant on a device. Stateful drawables, callback schedules, subclass hooks, and Android rendering require separate verification for any narrower change.
