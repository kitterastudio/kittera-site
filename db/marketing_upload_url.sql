-- Видеог холбоосоор оруулах (2026-12-18, CEO «терминалгүйгээр бүх бичлэгийг хуваарьт оруул»).
-- API-ийн хүсэлт ~16 KB-аас том бол Caddy татгалздаг тул хэсэгчилсэн upload (mkt_admin_upload_chunk) том видеонд ажиллахгүй.
-- Энэ функц зөвхөн Dreamina (*.capcut.com) холбоос авна; mkt.py publish (10 минут тутам) видеог татаж /media/uploads/<id>.mp4 болгоно.
-- approve = true бол CEO чатаар баталсан багц: status 'approved', while_paused (twofess41.sh-тэй адил).
-- Давхардахгүй: ижил тоглоом, гарчиг, цагтай пост байвал шинээр үүсгэхгүй.

alter table mkt_uploads add column if not exists source_url text;

create or replace function public.mkt_admin_upload_url(payload json)
returns jsonb
language plpgsql
volatile
security definer
set search_path = public, pg_temp
as $$
declare
  v_tok text; v_game text; v_title text; v_cap text; v_at timestamptz; v_ch jsonb; v_url text; v_ok boolean;
  v_batch text; v_trim numeric; v_id bigint; v_post bigint;
begin
  begin
    v_tok := coalesce(payload->>'token', '');
    v_game := payload->>'game';
    v_title := btrim(coalesce(payload->>'title', ''));
    v_cap := btrim(coalesce(payload->>'caption', ''));
    v_at := (payload->>'scheduled_at')::timestamptz;
    v_ch := coalesce((payload->'channels')::jsonb, '[]'::jsonb);
    v_url := btrim(coalesce(payload->>'url', ''));
    v_ok := coalesce((payload->>'approve')::boolean, false);
    v_batch := left(btrim(coalesce(payload->>'batch', '')), 40);
    v_trim := nullif(payload->>'trim', '')::numeric;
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
  if length(v_url) > 4000 or v_url !~ '^https://[a-z0-9-]+(\.[a-z0-9-]+)*\.capcut\.com/[^\s]*$' then
    return jsonb_build_object('ok', false, 'why', 'url');
  end if;
  if v_trim is not null and (v_trim < 3 or v_trim > 600) then return jsonb_build_object('ok', false, 'why', 'bad'); end if;
  select id into v_post from mkt_posts where game = v_game and hook = v_title and scheduled_at = v_at limit 1;
  if found then return jsonb_build_object('ok', true, 'post', v_post, 'dup', true); end if;
  insert into mkt_uploads (game, title, caption, scheduled_at, channels, size, source_url)
  values (v_game, v_title, v_cap, v_at, v_ch, 0, v_url) returning id into v_id;
  insert into mkt_posts (theme, game, card, card_kind, hook, caption, video, cover, status, scheduled_at, decided_at, decided_by, meta)
  values (v_game || ':upload', v_game, '', 'upload', v_title, v_cap, null, null,
          case when v_ok then 'approved' else 'draft' end, v_at,
          case when v_ok then now() end, case when v_ok then 'ceo' end,
          jsonb_build_object('kind', 'upload', 'upload_id', v_id, 'upload_pending', true, 'channels', v_ch, 'lang', 'en')
          || case when v_ok then jsonb_build_object('while_paused', 'true') else '{}'::jsonb end
          || case when v_batch <> '' then jsonb_build_object('batch', v_batch) else '{}'::jsonb end
          || case when v_trim is not null then jsonb_build_object('trim', v_trim) else '{}'::jsonb end)
  returning id into v_post;
  update mkt_uploads set post_id = v_post where id = v_id;
  return jsonb_build_object('ok', true, 'post', v_post);
end;
$$;

revoke all on function public.mkt_admin_upload_url(json) from public;
grant execute on function public.mkt_admin_upload_url(json) to anon, authenticated;
notify pgrst, 'reload schema';
