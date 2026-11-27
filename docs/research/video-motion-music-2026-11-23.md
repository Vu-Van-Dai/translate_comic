# Video motion, editing and music -- research and phases (2026-11-23)

The operator's report (2026-11-23): the renderer drew a new random offset for
every frame of a `shake` (the picture jumped instead of shaking along a
path), `punch` zoomed 12-42% within 0.2 s, framing ignored what was drawn,
effects alternated by image order rather than by content or music, and the
music was picked for variety (least-used track first) rather than for the
video's mood or for what comic edits actually use.

## What the reference projects do (the parts worth taking)

- **AutoFlip** (Google MediaPipe, Apache-2.0) and its Python port
  **pyautoflip** (MIT): detect faces / salient objects per frame, then solve
  one camera path for the whole scene (stationary, panning or tracking) and
  smooth it. Taken: plan the path per shot first, then follow it.
- **Katna** (MIT): smart crop scored by faces, edges, saliency and text.
  Taken: score each candidate window; cutting a face or a text box costs.
- **Face detection for anime/manga**: deepghs/anime_face_detection (MIT,
  YOLOv8 ONNX, F1 0.95) -- used; lbpcascade_animeface (OpenCV cascade,
  weaker, licence unclear) -- not used.
- **Beat/montage tools** (beatsync-engine, beat-synced-edit, MusicVideoCutter,
  muvid montage): cut on beats and change pace with the music's sections.
  librosa (already used) gives beats, onset strength, and structure
  (`librosa.segment`, novelty / recurrence) -- enough for downbeat-ish
  phrasing and section energy without a new dependency.
- **Mood of a track**: Essentia's pretrained classifiers (mood_happy / sad /
  relaxed / party / aggressive, MusiCNN / VGGish heads) are the standard;
  `essentia-tensorflow` has no Windows wheel. Alternatives that run here:
  LAION CLAP zero-shot through `transformers` (text prompts such as "sad
  piano ballad", "upbeat k-pop dance"), or librosa features (tempo, mode,
  energy, brightness) as a rule-based fallback.
- **Popularity / real use**: ytmusicapi (YouTube Music charts and search,
  no login), pylast (Last.fm tags and play counts, needs an API key),
  TikTok-Api (needs a browser session; fragile), ShazamIO (identify a sound
  from audio -- names the songs in our saved reference edits). Our own
  `workspace/_references` edits already say which sounds comic edits use.
- Rendering engines (Remotion, Revideo, Motion Canvas, editly, MLT,
  libopenshot, OpenTimelineIO) solve layout and compositing we already have;
  not adopted. 2.5D parallax (Parallax Studio, Kage) needs depth layers per
  image -- a possible later look, not a fix.

## Phases

1. **Camera + framing** -- DONE 2026-11-23: `video/camera.py` (planned eased
   moves, speed limits, smooth decaying shake, gentle punch), `video/framing.py`
   (faces, bubbles, ink centre, window scoring), panel/face-aware re-cut
   details in `folder.py`, zoom-blur transition halved. docs/video.md.
2. **Editing decisions** -- DONE 2026-11-23 (`video/edit.py`, `music.structure`). Planned as: shot order, length and motion from content and
   music: analyse the track's structure (beats, bar starts, section energy)
   and put cuts on bar/phrase starts, faster cuts in high-energy sections and
   holds in quiet ones; choose each shot's motion from its image (a wide
   multi-character scene drifts or pans, a close face pushes in slowly, an
   action/impact panel punches on a strong beat, a tall panel pans down)
   instead of cycling the recipe's list; transitions only on the cuts that
   the music marks.
3. **Music by mood and use** -- DONE 2026-11-23 (`video/mood.py`, `scripts/music_moods.py`;
   CLAP `laion/clap-htsat-unfused` -- `larger_clap_music`'s text tower is broken under
   transformers 5.19; CLAP misreads sung pop, so tags lead and CLAP decides only untagged
   tracks; arousal from loudness/onsets/tempo/brightness guards). Live trend data added
   the same day (the operator asked): `scripts/music_trends.py` -- TikTok comic-edit
   ledger + sound video counts through the project Edge, YouTube Music charts and
   views (ytmusicapi), a 0..1 trend score per track used by `mood.fit`, and a
   candidates list for sounds the library lacks. Not used: ShazamIO (unofficial
   Shazam API; the edits' own sound metadata already names the song), pylast (needs
   an API key), TikTok-Api (fragile; the project Edge reads the same pages). Planned as: a mood per track measured from the audio
   (CLAP zero-shot or features) plus where it came from (references, charts),
   a mood per video from the recipe / the agent's plan, a compatibility table
   that forbids sad-with-upbeat and the like, and variety only among tracks
   that fit. Optionally refresh "what comic edits use now" from saved
   references (ShazamIO names their sounds) and ytmusicapi charts.
