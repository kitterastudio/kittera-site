-- Удирдлагаас утаснаасаа видео оруулах (2026-12-15, CEO «видеог би хянаад батлаад, батлсныг нь хуваарьт оруулаад нийтлэх»).
-- Урсгал: start → chunk (base64, ≤3 MB) олон удаа → finish. finish нь mkt_posts-д ноорог (card_kind 'upload', video = null) үүсгэнэ.
-- mkt.py publish (10 минут тутам) хэсгүүдийг /media/uploads/<id>.mp4 болгож video-г бөглөнө. Батлагдсан үед л нийтлэгдэнэ
-- (автоматаар батлахгүй). Гараар ажиллуулна: marketing.sql-ийн дараа.

insert into mkt_themes (key, game, kind, label, weight, active) values
  ('twofess:upload', 'twofess', 'upload', 'Оруулсан видео', 0, false),
  ('meowfess:upload', 'meowfess', 'upload', 'Оруулсан видео', 0, false)
on conflict (key) do nothing;

create table if not exists mkt_uploads (
  id           bigserial primary key,
  created_at   timestamptz not null default now(),
  game         text not null,
  title        text not null,
  caption      text not null,
  scheduled_at timestamptz not null,
  channels     jsonb not null default '[]'::jsonb,
  size         bigint not null,
  post_id      bigint references mkt_posts(id) on delete set null
);
create table if not exists mkt_upload_chunks (
  upload_id bigint not null references mkt_uploads(id) on delete cascade,
  seq       integer not null,
  data      bytea not null,
  primary key (upload_id, seq)
);

create or replace function public.mkt_admin_upload_start(payload json)
returns jsonb
language plpgsql
volatile
security definer
set search_path = public, pg_temp
as $$
declare
  v_tok text; v_game text; v_title text; v_cap text; v_at timestamptz; v_ch jsonb; v_size bigint; v_id bigint;
begin
  begin
    v_tok := coalesce(payload->>'token', '');
    v_game := payload->>'game';
    v_title := btrim(coalesce(payload->>'title', ''));
    v_cap := btrim(coalesce(payload->>'caption', ''));
    v_at := (payload->>'scheduled_at')::timestamptz;
    v_ch := coalesce((payload->'channels')::jsonb, '[]'::jsonb);
    v_size := (payload->>'size')::bigint;
  exception when others then
    return jsonb_build_object('ok', false, 'why', 'bad');
  end;
  if not games_admin_ok(v_tok) then return jsonb_build_object('ok', false, 'why', 'auth'); end if;
  if v_game not in ('twofess', 'meowfess') then return jsonb_build_object('ok', false, 'why', 'game'); end if;
  if length(v_title) < 2 or length(v_title) > 100 then return jsonb_build_object('ok', false, 'why', 'title'); end if;
  if length(v_cap) < 10 or length(v_cap) > 2000 then return jsonb_build_object('ok', false, 'why', 'caption'); end if;
  if v_at is null or v_at < now() - interval '1 minute' or v_at > now() + interval '60 days' then
    return jsonb_build_object('ok', false, 'why', 'time');
  end if;
  if jsonb_typeof(v_ch) <> 'array' or jsonb_array_length(v_ch) = 0
     or exists (select 1 from jsonb_array_elements_text(v_ch) c where c not in ('facebook', 'instagram', 'youtube')) then
    return jsonb_build_object('ok', false, 'why', 'channels');
  end if;
  if v_size is null or v_size <= 0 or v_size > 300 * 1024 * 1024 then return jsonb_build_object('ok', false, 'why', 'size'); end if;
  -- Дуусаагүй хуучин оролдлогыг цэвэрлэнэ (хэсгүүд cascade-аар устна).
  delete from mkt_uploads where post_id is null and created_at < now() - interval '1 day';
  insert into mkt_uploads (game, title, caption, scheduled_at, channels, size)
  values (v_game, v_title, v_cap, v_at, v_ch, v_size) returning id into v_id;
  return jsonb_build_object('ok', true, 'id', v_id);
end;
$$;

create or replace function public.mkt_admin_upload_chunk(payload json)
returns jsonb
language plpgsql
volatile
security definer
set search_path = public, pg_temp
as $$
declare
  v_tok text; v_id bigint; v_seq integer; v_data bytea; v_up mkt_uploads; v_have bigint;
begin
  begin
    v_tok := coalesce(payload->>'token', '');
    v_id := (payload->>'id')::bigint;
    v_seq := (payload->>'seq')::integer;
    v_data := decode(payload->>'data', 'base64');
  exception when others then
    return jsonb_build_object('ok', false, 'why', 'bad');
  end;
  if not games_admin_ok(v_tok) then return jsonb_build_object('ok', false, 'why', 'auth'); end if;
  select * into v_up from mkt_uploads where id = v_id;
  if not found or v_up.post_id is not null then return jsonb_build_object('ok', false, 'why', 'gone'); end if;
  if v_seq is null or v_seq < 0 or v_seq > 1000 or v_data is null or length(v_data) = 0 or length(v_data) > 3 * 1024 * 1024 then
    return jsonb_build_object('ok', false, 'why', 'bad');
  end if;
  insert into mkt_upload_chunks (upload_id, seq, data) values (v_id, v_seq, v_data)
  on conflict (upload_id, seq) do update set data = excluded.data;
  select coalesce(sum(length(data)), 0) into v_have from mkt_upload_chunks where upload_id = v_id;
  if v_have > v_up.size then return jsonb_build_object('ok', false, 'why', 'size'); end if;
  return jsonb_build_object('ok', true);
end;
$$;

create or replace function public.mkt_admin_upload_finish(payload json)
returns jsonb
language plpgsql
volatile
security definer
set search_path = public, pg_temp
as $$
declare
  v_tok text; v_id bigint; v_n integer; v_up mkt_uploads; v_cnt integer; v_have bigint; v_post bigint;
begin
  begin
    v_tok := coalesce(payload->>'token', '');
    v_id := (payload->>'id')::bigint;
    v_n := (payload->>'n')::integer;
  exception when others then
    return jsonb_build_object('ok', false, 'why', 'bad');
  end;
  if not games_admin_ok(v_tok) then return jsonb_build_object('ok', false, 'why', 'auth'); end if;
  select * into v_up from mkt_uploads where id = v_id for update;
  if not found or v_up.post_id is not null then return jsonb_build_object('ok', false, 'why', 'gone'); end if;
  select count(*), coalesce(sum(length(data)), 0)
    into v_cnt, v_have from mkt_upload_chunks where upload_id = v_id;
  if v_cnt <> v_n or v_have <> v_up.size
     or (select coalesce(max(seq), -1) + 1 from mkt_upload_chunks where upload_id = v_id) <> v_n then
    return jsonb_build_object('ok', false, 'why', 'incomplete');
  end if;
  insert into mkt_posts (theme, game, card, card_kind, hook, caption, video, cover, status, scheduled_at, meta)
  values (v_up.game || ':upload', v_up.game, '', 'upload', v_up.title, v_up.caption, null, null, 'draft', v_up.scheduled_at,
          jsonb_build_object('kind', 'upload', 'upload_id', v_id, 'upload_pending', true, 'channels', v_up.channels, 'lang', 'en'))
  returning id into v_post;
  update mkt_uploads set post_id = v_post where id = v_id;
  return jsonb_build_object('ok', true, 'post', v_post);
end;
$$;

revoke all on mkt_uploads, mkt_upload_chunks from public, anon, authenticated;
revoke all on sequence mkt_uploads_id_seq from public, anon, authenticated;
revoke all on function public.mkt_admin_upload_start(json) from public;
revoke all on function public.mkt_admin_upload_chunk(json) from public;
revoke all on function public.mkt_admin_upload_finish(json) from public;
grant execute on function public.mkt_admin_upload_start(json) to anon, authenticated;
grant execute on function public.mkt_admin_upload_chunk(json) to anon, authenticated;
grant execute on function public.mkt_admin_upload_finish(json) to anon, authenticated;
