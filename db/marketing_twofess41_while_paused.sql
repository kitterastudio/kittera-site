-- 2026-12-18: Twofess-ийн 41 бичлэгийн багц (12/18-12/31) CEO чатаар баталсан («Тийм, нийтэл», 3/өдөр).
-- Маркетинг түр зогссон (paused) үед ч товлосон цагтаа гарахын тулд батлагдсан бүх Twofess постод while_paused тавина.
-- Давтан ажиллуулахад аюулгүй.
update mkt_posts
   set meta = coalesce(meta, '{}'::jsonb) || jsonb_build_object('while_paused', 'true')
 where game = 'twofess'
   and status = 'approved'
   and scheduled_at >= timestamptz '2026-12-18 00:00+08'
   and scheduled_at <  timestamptz '2027-01-01 00:00+08'
   and coalesce(meta->>'while_paused', '') <> 'true';
