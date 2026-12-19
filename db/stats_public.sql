-- ═════════════════════════════════════════════════════════════════════════
-- KITTERA · НИЙТИЙН СТАТИСТИК (2026-12-17, CEO «Windsor хэрэггүй», «байнга асуух биш»)
--
-- GitHub Actions (.github/workflows/stats.yml) 6 цаг тутам үүнийг дуудаж kittera-site-ийн `stats` салбарт
-- stats/latest.json болгон хадгална. Тэгснээр Claude серверт нэвтрэхгүйгээр шинжилнэ.
-- ЗӨВХӨН сошиалд аль хэдийн нийтэд харагддаг тоо: үзэлт, лайк, сэтгэгдлийн тоо, дагагч, постын дэгээ бичвэр, холбоос.
-- Хувийн insight (reach, хадгалалт, үзсэн хугацаа), сэтгэгдлийн бичвэр, токен, хүний мэдээлэл ОРОХГҮЙ.
-- `kind` = mkt_posts.card_kind (2026-12-18): гараар / бэлэн бичлэг / асуултын бичлэг / зураг гэж ялгаж харьцуулна.
-- channels.<ch>.status (2026-12-18): YouTube-ийн төлөв (ok, missing, private, rejected:<шалтгаан>), pull_youtube бөглөнө.
-- held (2026-12-18): meta.hold-оор зогсоосон, нийтлэгдээгүй постын тоо (тоглоомоор).
-- Идемпотент. Сервер kittera-sync.sh-аар өөрөө ажиллуулна.
-- ═════════════════════════════════════════════════════════════════════════
begin;

create or replace function public.mkt_stats_public(payload json default '{}'::json)
returns jsonb
language sql
stable
security definer
set search_path = public, pg_temp
as $$
  with pp as (
    select p.id, p.game, p.hook, p.card_kind, p.published_at, coalesce(p.meta->>'source', '') = 'external' as external, p.channels
      from mkt_posts p
     where p.status = 'published' and p.published_at > now() - interval '365 days'
  ), last_m as (
    select distinct on (m.post_id, m.channel) m.post_id, m.channel, m.day, m.views, m.likes, m.comments
      from mkt_metrics m join pp on pp.id = m.post_id
     order by m.post_id, m.channel, m.day desc
  )
  select jsonb_build_object(
    'last_day', (select max(day) from mkt_metrics),
    'posts', coalesce((
      select jsonb_agg(x order by (x->>'views')::bigint desc, x->>'published_at', (x->>'id')::bigint) from (
        select jsonb_build_object(
          'id', pp.id, 'game', pp.game, 'hook', pp.hook, 'kind', pp.card_kind, 'external', pp.external,
          'published_at', to_char(pp.published_at at time zone 'Asia/Ulaanbaatar', 'YYYY-MM-DD"T"HH24:MI"+08"'),
          'views', coalesce((select sum(coalesce(l.views, 0)) from last_m l where l.post_id = pp.id), 0),
          'channels', coalesce((select jsonb_object_agg(c.key, jsonb_build_object(
              'url', c.value->>'url', 'status', c.value->>'status', 'day', l.day, 'views', l.views, 'likes', l.likes, 'comments', l.comments))
            from jsonb_each(pp.channels) c left join last_m l on l.post_id = pp.id and l.channel = c.key
           where c.value ? 'id'), '{}'::jsonb)) as x
          from pp) q), '[]'::jsonb),
    'daily', coalesce((
      select jsonb_agg(jsonb_build_object('post_id', m.post_id, 'channel', m.channel, 'day', m.day,
                                          'views', m.views, 'likes', m.likes, 'comments', m.comments)
                       order by m.day, m.post_id, m.channel)
        from mkt_metrics m join pp on pp.id = m.post_id where m.day > current_date - 90), '[]'::jsonb),
    'held', (select count(*) from mkt_posts where meta->>'hold' is not null and status in ('draft', 'approved')),
    'held_by_game', coalesce((select jsonb_object_agg(game, n) from (select game, count(*) n from mkt_posts
        where meta->>'hold' is not null and status in ('draft', 'approved') group by game) h), '{}'::jsonb),
    'followers', coalesce((
      select jsonb_agg(jsonb_build_object('day', f.day, 'channel', f.channel, 'n', f.n) order by f.day, f.channel)
        from mkt_followers f where f.day > current_date - 90), '[]'::jsonb));
$$;

revoke all on function public.mkt_stats_public(json) from public;
grant execute on function public.mkt_stats_public(json) to anon, authenticated;

commit;
