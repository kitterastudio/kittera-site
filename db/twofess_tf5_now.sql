-- 2026-12-16 CEO «Эхний бичлэгийг өнөө одоо шууд нэгийг нь хий... Өдөрт 3 бичлэгээ оргил цагаар нь аналитика харж байгаад».
-- Ноосон бөмбөгийг одоо гаргана (publish 10 минут тутам). Үлдсэн 4-ийг mkt.py retime_auto оргил цагт байрлуулна (refill 10 минут тутам).
-- Давтахад аюулгүй: зөвхөн нийтлэгдээгүй, батлагдсан пост.
update mkt_posts set scheduled_at = now(), status = 'approved', error = null
 where meta->>'batch' = 'tf5-1216' and video like '/media/uploads/tf5-1.mp4%' and status in ('approved', 'failed')
   and published_at is null;
update mkt_posts set meta = meta || '{"auto_time": "true"}'
 where meta->>'batch' = 'tf5-1216' and video not like '/media/uploads/tf5-1.mp4%' and status = 'approved';
