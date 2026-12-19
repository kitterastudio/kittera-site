-- 2026-12-18: CEO шийдвэр: Kittera-д зөвхөн Twofess үлдэнэ. Meowfess-ийн аль хэдийн товлосон постууд дуустлаа гарна
-- (CEO: «хуваарьт хийчихсэн байсан контентууд ... тэр чигээр нь үргэлжлүүлээд дуусчих»). Шинэ ноорог, нөхөлт зөвхөн Twofess-д.
-- Давтан ажиллуулахад аюулгүй.
begin;
update mkt_settings set games = '{twofess}', updated_at = now() where games is distinct from '{twofess}';
commit;
