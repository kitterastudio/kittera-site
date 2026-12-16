-- 2026-12-16 CEO батласан Twofess-ийн 5 бичлэг, өдөрт 3. Давтаж ажиллуулахад дахин үүсгэхгүй.
insert into mkt_posts (theme, game, card, card_kind, hook, caption, video, cover, status, scheduled_at, decided_at, decided_by, meta)
select 'twofess:upload', 'twofess', '', 'upload', v.hook, v.caption,
       '/media/uploads/tf5-' || v.n || '.mp4?v=1', '/media/uploads/tf5-' || v.n || '.jpg?v=1',
       'approved', v.at::timestamptz, now(), 'ceo',
       jsonb_build_object('kind', 'upload', 'lang', 'en', 'batch', 'tf5-1216', 'while_paused', 'true',
                          'channels', jsonb_build_array('facebook', 'instagram', 'youtube'))
from (values
 (1, '2026-12-17 09:00+08', 'He pulled one hair and unraveled everything',
  E'He only wanted to fix one tiny hair... 🧶😂\n\nTag the person who always "fixes" just one thing.\n\nPlay the daily couple question game: twofess.kittera.com\n\n#couplegoals #couplehumor #relationshipmemes #catcouple #twofess'),
 (2, '2026-12-17 13:00+08', 'She said she wasn''t hungry',
  E'"I''m not hungry." 🍟 Every boyfriend knows what comes next.\n\nHe came prepared though. Would yours?\n\nOne question a day for couples: twofess.kittera.com\n\n#girlfriendhumor #couplegoals #relatable #catcouple #twofess'),
 (3, '2026-12-17 21:00+08', 'When he''s too cute not to bite',
  E'Cute aggression is real 😤💕 Who else wants to bite their partner when they look too cute?\n\nSend this to them. Then answer today''s couple question together: twofess.kittera.com\n\n#cuteaggression #couplegoals #boyfriend #catcouple #twofess'),
 (4, '2026-12-18 09:00+08', 'When your man cooks for you',
  E'Nothing beats a hug from behind while he cooks 🍳🥰\n\nTag the one who cooks for you.\n\nGet closer with one question a day: twofess.kittera.com\n\n#whenhecooks #couplegoals #lovelanguage #catcouple #twofess'),
 (5, '2026-12-18 13:00+08', 'The daily kiss check-in',
  E'Kitchen, desk, couch: the daily kiss check-in 😘 Do you two do this?\n\nKeep the spark with a daily couple question: twofess.kittera.com\n\n#couplegoals #kisscheck #relationshipgoals #catcouple #twofess')
) as v(n, at, hook, caption)
where not exists (select 1 from mkt_posts where meta->>'batch' = 'tf5-1216');
select id, scheduled_at at time zone 'Asia/Ulaanbaatar' as ub, hook from mkt_posts where meta->>'batch' = 'tf5-1216' order by scheduled_at;
