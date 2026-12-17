-- ═════════════════════════════════════════════════════════════════════════
-- KITTERA · АВТОМАТ МАРКЕТИНГ (2026-12-08)
--
-- Сервер өдөр бүр reels-ийн ноорог бэлдэнэ (mkt/mkt.py draft), удирдлагын «Маркетинг» табаас батална,
-- товлосон цагт Facebook, Instagram-д нийтэлнэ (publish), хандалт, сэтгэгдлийг татна (pull),
-- аль сэдэв сайн ажилласныг тооцож дараагийн сонголтын жинг өөрчилнө (analyze).
--
-- ХИЛ: ⛔ хүснэгтүүд anon/authenticated-д ХААЛТТАЙ. Удирдлагын 3 функц л нээлттэй, хүчинтэй токен шаардана
--      (games_admin_sessions, db/games_admin.sql). Ажлын скрипт DB-ийн эзний эрхээр холбогдоно.
-- Сэтгэгдлээс зөвхөн БИЧВЭР хадгална (нэр, профайл хадгалахгүй).
--
-- ГАРААР ажиллуулна. Идемпотент. db/games_admin.sql-ийн ДАРАА:
--   ssh -i ~/.ssh/kittera root@api.kittera.com 'cd /opt/games && docker compose exec -T db psql -U games -d games -v ON_ERROR_STOP=1' < db/marketing.sql
-- ═════════════════════════════════════════════════════════════════════════

begin;

create table if not exists mkt_settings (
  id          integer primary key default 1,
  paused      boolean not null default false,
  auto_from   timestamptz,                 -- энэ мөчөөс хойш ноорог батлалгүйгээр нийтлэгдэнэ; null = үргэлж батална
  per_day     integer not null default 1,
  post_hour   integer not null default 20, -- Улаанбаатарын цаг
  channels    text[]  not null default '{facebook,instagram,youtube}',
  games       text[]  not null default '{meowfess,twofess}',
  updated_at  timestamptz not null default now(),
  constraint mkt_settings_one check (id = 1),
  constraint mkt_settings_per_day check (per_day between 0 and 3),
  constraint mkt_settings_hour check (post_hour between 0 and 23)
);
-- Аль суваг холбогдсоныг publish ажил 10 минут тутам бичнэ (токен DB-д биш, mkt.env-д байдаг тул удирдлагын хуудас эндээс мэднэ).
alter table mkt_settings add column if not exists ready jsonb not null default '{}'::jsonb;
-- YouTube Shorts (2026-12-08): суваг холбогдмогц (mkt.env YT_*) нийтлэгдэнэ.
update mkt_settings set channels = array_append(channels, 'youtube') where id = 1 and not ('youtube' = any(channels));
-- Эхний 14 хоног батлуулна (CEO 2026-12-08), дараа нь бүрэн автомат.
insert into mkt_settings (id, auto_from) values (1, now() + interval '14 days') on conflict (id) do nothing;

create table if not exists mkt_themes (
  key        text primary key,            -- 'meowfess:friends:q'
  game       text not null,
  deck       text,
  kind       text,
  label      text not null,
  weight     numeric not null default 1,  -- сонгогдох магадлалын жин (analyze шинэчилнэ)
  posts      integer not null default 0,
  score      numeric,                     -- сүүлийн шинжилгээний оноо (1 = дундаж)
  active     boolean not null default true,
  updated_at timestamptz not null default now()
);

create table if not exists mkt_posts (
  id           bigserial primary key,
  created_at   timestamptz not null default now(),
  theme        text not null references mkt_themes(key),
  game         text not null,
  card         text not null,             -- видеон дээрх асуулт
  card_kind    text,
  hook         text not null,             -- видеоны эхний бичвэр
  caption      text not null,
  video        text,                      -- /media/reels/<id>.mp4
  cover        text,
  status       text not null default 'draft',
  scheduled_at timestamptz not null,
  decided_at   timestamptz,
  decided_by   text,                      -- 'admin' | 'auto'
  published_at timestamptz,
  channels     jsonb not null default '{}'::jsonb,  -- {"facebook":{"id":..,"url":..,"err":..}}
  error        text,
  meta         jsonb not null default '{}'::jsonb,
  constraint mkt_posts_status check (status in ('draft','approved','rejected','publishing','published','failed'))
);
create index if not exists mkt_posts_sched_idx on mkt_posts (scheduled_at);
-- Гадны пост (mkt.py pull, 2026-12-17): 'instagram:<id>' гэх мэт, давхар нэмэхгүйн тулд.
create index if not exists mkt_posts_ext_idx on mkt_posts ((meta->>'ext'));

create table if not exists mkt_metrics (
  post_id      bigint not null references mkt_posts(id),
  channel      text not null,
  day          date not null,
  views        integer,
  reach        integer,
  likes        integer,
  comments     integer,
  shares       integer,
  saves        integer,
  avg_watch_s  numeric,
  fetched_at   timestamptz not null default now(),
  primary key (post_id, channel, day)
);

create table if not exists mkt_comments (
  id           text primary key,          -- '<channel>:<гадаад id>'
  post_id      bigint references mkt_posts(id),
  channel      text not null,
  created_at   timestamptz,
  text         text not null,
  category     text,                      -- question | praise | complaint | idea | other | spam
  analyzed_at  timestamptz
);

create table if not exists mkt_reports (
  id          bigserial primary key,
  created_at  timestamptz not null default now(),
  period_from date not null,
  period_to   date not null,
  summary     text not null,
  data        jsonb not null default '{}'::jsonb
);

-- Дагагчийн тоо (2026-12-09): `mkt.py pull` суваг бүрт өдөрт нэг мөр. Өсөлтийг эндээс (тайлан, удирдлагын «Сувгууд»).
create table if not exists mkt_followers (
  day      date not null,
  channel  text not null,
  n        integer not null,
  at       timestamptz not null default now(),
  primary key (day, channel)
);

-- Токен шалгагч. Гаднаас дуудагдахгүй.
create or replace function public.games_admin_ok(p_tok text)
returns boolean
language sql
stable
security definer
set search_path = public, pg_temp
as $$
  select coalesce(p_tok, '') <> '' and exists (
    select 1 from games_admin_sessions
     where token_hash = encode(sha256(convert_to(p_tok, 'UTF8')), 'hex') and expires_at > now());
$$;

-- Удирдлагын хуудсанд хэрэгтэй бүгд нэг дор.
create or replace function public.mkt_admin_state(payload json)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_temp
as $$
declare
  v_tok text;
begin
  begin v_tok := coalesce(payload->>'token', ''); exception when others then v_tok := ''; end;
  if not games_admin_ok(v_tok) then
    return jsonb_build_object('ok', false, 'why', 'auth');
  end if;
  return jsonb_build_object('ok', true,
    'now', now(),
    'settings', (select to_jsonb(s) - 'id' from mkt_settings s where id = 1),
    'posts', coalesce((
      select jsonb_agg(x order by x->>'scheduled_at' desc) from (
        select to_jsonb(p) - 'meta' || jsonb_build_object(
                 'metrics', coalesce((
                   select jsonb_object_agg(m.channel, to_jsonb(m) - 'post_id' - 'channel')
                     from (select distinct on (channel) * from mkt_metrics where post_id = p.id order by channel, day desc) m
                 ), '{}'::jsonb),
                 'n_comments', (select count(*) from mkt_comments c where c.post_id = p.id),
                 'music', p.meta->>'music',
                 'cta', p.meta->>'cta') as x
          from mkt_posts p
         where coalesce(p.meta->>'source', '') <> 'external'
         order by p.scheduled_at desc
         limit 60) q), '[]'::jsonb),
    -- «Бүх пост · үзэлтээр» (2026-12-17): сувгийн БҮХ пост (гараар оруулсан ч), суваг бүрийн сүүлийн хандалтын нийлбэрээр.
    'top', coalesce((
      select jsonb_agg(x order by (x->>'views')::bigint desc, x->>'published_at' desc) from (
        select jsonb_build_object('id', p.id, 'game', p.game, 'hook', p.hook, 'published_at', p.published_at,
                 'external', coalesce(p.meta->>'source', '') = 'external', 'channels', p.channels,
                 'metrics', coalesce((select jsonb_object_agg(m.channel, jsonb_build_object('views', m.views, 'likes', m.likes,
                                        'comments', m.comments, 'day', m.day))
                                        from (select distinct on (channel) * from mkt_metrics where post_id = p.id order by channel, day desc) m), '{}'::jsonb),
                 'views', coalesce((select sum(coalesce(m.views, 0)) from (select distinct on (channel) views from mkt_metrics
                                     where post_id = p.id order by channel, day desc) m), 0)) as x
          from mkt_posts p
         where p.status = 'published'
         order by p.published_at desc
         limit 300) q), '[]'::jsonb),
    'themes', coalesce((select jsonb_agg(to_jsonb(t) order by t.weight desc, t.key) from mkt_themes t
                         where t.key not like '%:external'), '[]'::jsonb),
    'report', (select to_jsonb(r) from mkt_reports r order by id desc limit 1),
    -- «Зорилго ба үр дүн» карт: сүүлийн 30 хоногт сошиал сувгаас тоглоомд орсон хүн (?s= / utm_source).
    -- Meowfess = тоглоом эхлүүлсэн (helchih_plays start), Twofess = бүртгүүлсэн гишүүн (tf_members). Туршилтын мөр орохгүй.
    'visits', jsonb_build_object(
      'meowfess', coalesce((select jsonb_object_agg(coalesce(nullif(src, ''), 'unknown'), n) from (
          select src, count(*) n from helchih_plays
           where kind = 'start' and not is_test and created_at >= now() - interval '30 days' group by src) v), '{}'::jsonb),
      'twofess', coalesce((select jsonb_object_agg(coalesce(nullif(src, ''), 'unknown'), n) from (
          select m.src, count(*) n from tf_members m join tf_couples c on c.id = m.couple_id
           where not c.is_test and m.created_at >= now() - interval '30 days' group by m.src) v), '{}'::jsonb)),
    'followers', coalesce((select jsonb_agg(jsonb_build_object('day', f.day, 'channel', f.channel, 'n', f.n) order by f.day)
                            from mkt_followers f where f.day >= current_date - 40), '[]'::jsonb),
    'comments', coalesce((
      select jsonb_agg(to_jsonb(c) - 'id' order by c.created_at desc) from (
        select * from mkt_comments order by created_at desc nulls last limit 40) c), '[]'::jsonb)
  );
end;
$$;

-- Нэг постыг батлах, татгалзах, бичвэрийг засах.
create or replace function public.mkt_admin_post(payload json)
returns jsonb
language plpgsql
volatile
security definer
set search_path = public, pg_temp
as $$
declare
  v_tok text; v_id bigint; v_act text; v_cap text; v_row mkt_posts;
begin
  begin
    v_tok := coalesce(payload->>'token', '');
    v_id  := (payload->>'id')::bigint;
    v_act := coalesce(payload->>'action', '');
    v_cap := payload->>'caption';
  exception when others then
    return jsonb_build_object('ok', false, 'why', 'bad');
  end;
  if not games_admin_ok(v_tok) then
    return jsonb_build_object('ok', false, 'why', 'auth');
  end if;
  select * into v_row from mkt_posts where id = v_id for update;
  if not found then return jsonb_build_object('ok', false, 'why', 'gone'); end if;
  -- Нийтлэгдэж эхэлсэн, нийтлэгдсэн постыг өөрчлөхгүй.
  if v_row.status not in ('draft', 'approved', 'rejected') then
    return jsonb_build_object('ok', false, 'why', 'locked');
  end if;
  if v_act = 'approve' then
    -- Цаг нь өнгөрсөн ноорог батлагдвал 5 минутын дараа нийтлэгдэнэ.
    update mkt_posts set status = 'approved', decided_at = now(), decided_by = 'admin',
           scheduled_at = case when scheduled_at < now() then now() + interval '5 minutes' else scheduled_at end
     where id = v_id;
  elsif v_act = 'reject' then
    update mkt_posts set status = 'rejected', decided_at = now(), decided_by = 'admin' where id = v_id;
  elsif v_act = 'edit' then
    if v_cap is null or length(btrim(v_cap)) < 10 or length(v_cap) > 2000 then
      return jsonb_build_object('ok', false, 'why', 'caption');
    end if;
    update mkt_posts set caption = btrim(v_cap) where id = v_id;
  else
    return jsonb_build_object('ok', false, 'why', 'bad');
  end if;
  return jsonb_build_object('ok', true);
end;
$$;

-- Тохиргоо: түр зогсоох, автомат эхлэх огноо, өдөрт хэдэн пост, хэдэн цагт.
create or replace function public.mkt_admin_settings(payload json)
returns jsonb
language plpgsql
volatile
security definer
set search_path = public, pg_temp
as $$
declare
  v_tok text; v_p jsonb;
begin
  begin
    v_tok := coalesce(payload->>'token', '');
    v_p := payload::jsonb;
  exception when others then
    return jsonb_build_object('ok', false, 'why', 'bad');
  end;
  if not games_admin_ok(v_tok) then
    return jsonb_build_object('ok', false, 'why', 'auth');
  end if;
  begin
    update mkt_settings set
      paused    = case when v_p ? 'paused' then (v_p->>'paused')::boolean else paused end,
      auto_from = case when v_p ? 'auto_from' then nullif(v_p->>'auto_from', '')::timestamptz else auto_from end,
      per_day   = case when v_p ? 'per_day' then (v_p->>'per_day')::integer else per_day end,
      post_hour = case when v_p ? 'post_hour' then (v_p->>'post_hour')::integer else post_hour end,
      updated_at = now()
     where id = 1;
  exception when others then
    return jsonb_build_object('ok', false, 'why', 'bad');
  end;
  return jsonb_build_object('ok', true);
end;
$$;

revoke all on mkt_settings, mkt_themes, mkt_posts, mkt_metrics, mkt_comments, mkt_reports, mkt_followers from public, anon, authenticated;
revoke all on sequence mkt_posts_id_seq, mkt_reports_id_seq from public, anon, authenticated;
revoke all on function public.games_admin_ok(text) from public;
revoke all on function public.mkt_admin_state(json) from public;
revoke all on function public.mkt_admin_post(json) from public;
revoke all on function public.mkt_admin_settings(json) from public;
grant execute on function public.mkt_admin_state(json) to anon, authenticated;
grant execute on function public.mkt_admin_post(json) to anon, authenticated;
grant execute on function public.mkt_admin_settings(json) to anon, authenticated;

commit;

notify pgrst, 'reload schema';
