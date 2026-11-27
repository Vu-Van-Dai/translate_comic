---
name: video-motion-music-upgrade
description: "2026-11-23 user asked to fix video motion (jumping shake, 12-42% punch), framing, edit rhythm and mood-based music; phased; Phase 1 (camera+framing) done"
metadata:
  node_type: memory
  type: project
  originSessionId: 24b5e041-b178-4e20-948b-5c2f729f6c34
  modified: 2026-11-23T12:35:53.025Z
---

User 2026-11-23 (before returning to PSD review): fix the video generator -- smooth planned camera moves, smart framing
(faces/bubbles), editing decisions from content + music, and music chosen by mood/real use (not variety). Free to reuse
open source; phases OK. Plan + sources: docs/research/video-motion-music-2026-11-23.md.

Phase 1 DONE 11-23: comic/video/camera.py (plan_move/at), comic/video/framing.py (anime face ONNX models/anime_face_v1.4_s.onnx,
bubbles, window scoring), folder._detail_crops, docs/video.md "Camera and framing". Samples rendered in scratchpad
(sample_beat_music.mp4, sample_dreamy_music.mp4) for the user to judge.
Phase 2 DONE 11-23 (user said continue): comic/video/edit.py (content_of, choose_motion, choose_transition, cut_grid with phrase holds + end-stub merge), music.structure (bars, beat_strength, sections), gate._motions_by_content.
Phase 3 DONE 11-23: comic/video/mood.py (MOODS, TAG_MOODS, COMPAT, AROUSAL, fit, pick GOOD_FIT 0.6), recipes got mood=, assign() picks by mood, `comic video music --mood X`, scripts/music_moods.py -> assets/music/.analysis/moods.json (CLAP laion/clap-htsat-unfused; larger_clap_music text tower BROKEN on transformers 5.19). 40 sample folders -> 40 distinct tracks, all fit >= 0.8.
Live trend data DONE 11-23 (user asked): scripts/music_trends.py charts|tiktok|report|add|all -> ledger workspace/_references/trends/edits.jsonl (518 comic edits from 12 tags + 3 channels), TikTok sound video counts (from /api/music/detail/), YT Music charts VN/KR/US/JP/global + views (ytmusicapi installed), assets/music/.analysis/trends.json score used by mood.trend (USE_WEIGHT 0.2), candidates workspace/_logs/music_candidates.md (listen first: some 'original sound' are news/sports). Re-run `python scripts/music_trends.py all` every 1-2 weeks / before a video batch (opens+closes project Edge itself). Existing workspace/_logs/folder_videos.json plans keep their old track picks (only new folders use mood picks).

**Why:** user saw images jump and harsh zooms; music mismatched mood (assign() picked least-used track first).
**How to apply:** after adding tracks re-run scripts/music_moods.py; when picking music for chapter videos use `comic video music --mood`; never put our Vietnamese pages in videos ([[video-feature]]).
Related: [[channel-videos]], [[video-mood-and-captions]].

11-26 test videos (user asked, 4): D:\project tranlate\video_tests\2026-11-26 (script scratchpad vtest_mood.py, copies images, renders there). Found: tag 'pop' maps to happy -> sad pop (Ariana 'hate that i made you love me') picked for a happy video. Hand-tagged 30 known songs in library.yaml (sad ones lost 'pop'). 48 tracks still have no mood tag (CLAP-only, often wrong: YOASOBI->funny etc.); ~10 pop-only Taylor/K-pop remain 'happy' by tag. Awaiting the user's verdict on the 4 videos.
11-26 user: 'why is it all instrumental?' -> mood.pick now prefers tracks NOT tagged 'instrumental' (27 tagged via AudioSet AST, scripts/music_vocals.py: instr 0.00-0.01, sung 0.02+; CLAP useless for vocals). Test videos 1-3 re-rendered with sung songs (Safe & Sound, Yoru ni Kakeru, Nhac Trung Co Phong); 4 = Cruel Summer. Awaiting verdict.
