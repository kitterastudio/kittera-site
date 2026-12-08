-- ═════════════════════════════════════════════════════════════════════════
-- KITTERA · УДИРДЛАГЫН ХЭСЭГ: НУУЦ ҮГЭЭР НЭВТРЭХ, ТОГЛОЛТЫН ТОО (2026-12-07)
--
-- kittera.com/admin/ нь өөр системтэй холбоогүй, өөрийн нууц үгтэй. Нууц үгийг эзэн НЭГ удаа өөрөө үүсгэнэ:
-- `setup_until` хугацаанд л үүсгэх боломжтой, үүссэний дараа хаагдана. Нууц үг DB-д ХЭШЭЭР (давс + sha256 × 20000).
-- Нэвтэрмэгц 30 хоногийн токен өгнө (DB-д токены хэш л хадгалагдана).
--
-- ХИЛ: ⛔ хүснэгтүүд anon/authenticated-д ХААЛТТАЙ, зөвхөн 5 функц нээлттэй (security definer).
--      Буруу оролдлого: нэг IP-ээс цагт 10, бүгдээс 10 минутад 50 → түр хаана.
--      Тоглолтын түүхий мөрийг (ip_hash-гүй) зөвхөн хүчинтэй токенд өгнө.
--
-- Нууц үгээ мартвал (эзний холболтоор):
--   update games_admin set pass_hash = null, pass_salt = null, setup_until = now() + interval '1 hour' where id = 1;
--   delete from games_admin_sessions;
--
-- ГАРААР ажиллуулна. Идемпотент.
-- Kittera-гийн сервер (2026-12-07-нөөс). Хэлчихийн db/helchih_plays.sql, db/helchih_community.sql ба twofess репогийн db/twofess.sql-ийн ДАРАА:
--   ssh -i ~/.ssh/kittera root@api.kittera.com 'cd /opt/games && docker compose exec -T db psql -U games -d games -v ON_ERROR_STOP=1' < db/games_admin.sql
-- ═════════════════════════════════════════════════════════════════════════

begin;

create table if not exists games_admin (
  id          integer primary key default 1,
  pass_salt   text,
  pass_hash   text,
  setup_until timestamptz,
  updated_at  timestamptz not null default now(),
  constraint games_admin_one check (id = 1)
);

create table if not exists games_admin_sessions (
  token_hash  text primary key,
  created_at  timestamptz not null default now(),
  expires_at  timestamptz not null
);

create table if not exists games_admin_fails (
  id       bigserial primary key,
  ip_hash  text not null default '',
  at       timestamptz not null default now()
);
create index if not exists games_admin_fails_at_idx on games_admin_fails (at desc);

-- Анх: нууц үг үүсгэх цонх 3 цаг нээлттэй. Мөр байгаа бол хөндөхгүй.
insert into games_admin (id, setup_until) values (1, now() + interval '3 hours') on conflict (id) do nothing;

create or replace function public.games_pw_hash(p text, salt text)
returns text
language plpgsql
immutable
set search_path = public, pg_temp
as $$
declare
  h bytea := convert_to(salt || ':' || p, 'UTF8');
  s bytea := convert_to(salt, 'UTF8');
  i integer;
begin
  for i in 1..20000 loop
    h := sha256(h || s);
  end loop;
  return encode(h, 'hex');
end;
$$;

create or replace function public.games_ip_hash()
returns text
language plpgsql
stable
set search_path = public, pg_temp
as $$
declare
  v_hdr jsonb;
  v_ip  text;
begin
  begin
    v_hdr := coalesce(nullif(current_setting('request.headers', true), '')::jsonb, '{}'::jsonb);
  exception when others then
    v_hdr := '{}'::jsonb;
  end;
  v_ip := btrim(split_part(coalesce(v_hdr->>'x-forwarded-for', v_hdr->>'x-real-ip', ''), ',', 1));
  if v_ip = '' then return ''; end if;
  return left(md5('games:' || v_ip), 12);
end;
$$;

create or replace function public.games_new_token()
returns jsonb
language plpgsql
volatile
set search_path = public, pg_temp
as $$
declare
  t text := replace(gen_random_uuid()::text, '-', '') || replace(gen_random_uuid()::text, '-', '');
begin
  delete from games_admin_sessions where expires_at < now();
  insert into games_admin_sessions (token_hash, expires_at)
  values (encode(sha256(convert_to(t, 'UTF8')), 'hex'), now() + interval '30 days');
  return jsonb_build_object('ok', true, 'token', t);
end;
$$;

-- POST /rpc/games_admin_state  → {setup: true} бол нууц үг үүсгэх цонх нээлттэй
create or replace function public.games_admin_state(payload json default '{}')
returns jsonb
language sql
stable
security definer
set search_path = public, pg_temp
as $$
  select jsonb_build_object('ok', true, 'setup',
    coalesce((select pass_hash is null and setup_until > now() from games_admin where id = 1), false));
$$;

-- POST /rpc/games_admin_setup  {pass}  → нууц үгийг НЭГ удаа үүсгэнэ
create or replace function public.games_admin_setup(payload json)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_pass text;
  v_salt text := replace(gen_random_uuid()::text, '-', '');
  n      integer;
begin
  begin
    v_pass := coalesce(payload->>'pass', '');
  exception when others then
    return jsonb_build_object('ok', false, 'why', 'bad');
  end;
  if length(v_pass) < 10 or length(v_pass) > 200 then
    return jsonb_build_object('ok', false, 'why', 'short');
  end if;
  update games_admin
     set pass_salt = v_salt, pass_hash = games_pw_hash(v_pass, v_salt), setup_until = null, updated_at = now()
   where id = 1 and pass_hash is null and setup_until > now();
  get diagnostics n = row_count;
  if n = 0 then
    return jsonb_build_object('ok', false, 'why', 'closed');
  end if;
  return games_new_token();
end;
$$;

-- POST /rpc/games_admin_login  {pass}  → {ok, token}
create or replace function public.games_admin_login(payload json)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_pass text;
  v_ip   text := games_ip_hash();
  a      games_admin%rowtype;
begin
  if (v_ip <> '' and (select count(*) from games_admin_fails where ip_hash = v_ip and at > now() - interval '1 hour') >= 10)
     or (select count(*) from games_admin_fails where at > now() - interval '10 minutes') >= 50 then
    return jsonb_build_object('ok', false, 'why', 'locked');
  end if;
  begin
    v_pass := coalesce(payload->>'pass', '');
  exception when others then
    v_pass := '';
  end;
  select * into a from games_admin where id = 1;
  if a.pass_hash is null or v_pass = '' or games_pw_hash(v_pass, a.pass_salt) <> a.pass_hash then
    insert into games_admin_fails (ip_hash) values (v_ip);
    return jsonb_build_object('ok', false, 'why', 'wrong');
  end if;
  return games_new_token();
end;
$$;

-- POST /rpc/games_admin_logout  {token}
create or replace function public.games_admin_logout(payload json)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
  delete from games_admin_sessions
   where token_hash = encode(sha256(convert_to(coalesce(payload->>'token', ''), 'UTF8')), 'hex');
  return jsonb_build_object('ok', true);
exception when others then
  return jsonb_build_object('ok', false);
end;
$$;

-- POST /rpc/games_admin_stats  {token}  → тоглоом бүрийн мөрүүд (ip_hash-гүй)
create or replace function public.games_admin_stats(payload json)
returns jsonb
language plpgsql
stable
security definer
set search_path = public, pg_temp
as $$
declare
  v_tok text;
begin
  begin
    v_tok := coalesce(payload->>'token', '');
  exception when others then
    v_tok := '';
  end;
  if v_tok = '' or not exists (
       select 1 from games_admin_sessions
        where token_hash = encode(sha256(convert_to(v_tok, 'UTF8')), 'hex') and expires_at > now()) then
    return jsonb_build_object('ok', false, 'why', 'auth');
  end if;
  return jsonb_build_object('ok', true, 'games', jsonb_build_object(
    'helchih', jsonb_build_object(
      'plays', coalesce((select jsonb_agg(jsonb_build_object(
                 'id', id, 'created_at', created_at, 'kind', kind, 'game', game, 'device', device, 'decks', decks,
                 'players', players, 'len', len, 'cards', cards, 'ok', ok, 'no', no, 'is_test', is_test, 'src', src) order by id)
               from helchih_plays), '[]'::jsonb),
      'votes', coalesce((select jsonb_agg(jsonb_build_object('v', v, 'is_test', is_test)) from helchih_votes), '[]'::jsonb),
      'questions', coalesce((select jsonb_agg(jsonb_build_object('status', status, 'is_test', is_test)) from helchih_questions), '[]'::jsonb)
    ),
    -- Twofess: Meowfess-ийн plays-тэй ИЖИЛ хэлбэрт хувиргана. Нэг «бүлэг» = хос нэг өдөр (УБ) апп-д ирсэн нь
    -- (хос үүсгэсэн, нэгдсэн эсвэл хариулсан). «Дуусгасан» = тэр өдөр хоёулаа нэг асуултад хариулсан. device = тэр өдөр эхэлж
    -- ирсэн хүний утас, src = тэр хүн хаанаас ирсэн. Түгжээтэй контент байхгүй тул lock/unlock мөр гарахгүй.
    'twofess', jsonb_build_object(
      'plays', coalesce((
        with ev as (
          select m.couple_id cid, m.created_at at, m.id mid from tf_members m
          union all
          select a.couple_id, a.created_at, a.member_id from tf_answers a
        ), sess as (
          select cid, (at at time zone 'Asia/Ulaanbaatar')::date d, min(at) first_at,
                 (array_agg(mid order by at))[1] first_mid
            from ev group by 1, 2
        ), fin as (
          select couple_id cid, max(created_at) at from tf_answers group by couple_id, pos having count(*) >= 2
        ), rows as (
          select s.first_at at, 'start' kind, s.cid, s.d, m.device, m.src,
                 (select count(*) from tf_members x where x.couple_id = s.cid and x.created_at <= s.first_at + interval '1 day')::int players,
                 0 cards
            from sess s join tf_members m on m.id = s.first_mid
          union all
          select f.at, 'end', f.cid, (f.at at time zone 'Asia/Ulaanbaatar')::date, '', '', 2, 1 from fin f
        )
        select jsonb_agg(jsonb_build_object(
                 'id', r.cid, 'created_at', r.at, 'kind', r.kind, 'game', 'tf' || r.cid || 'd' || to_char(r.d, 'YYYYMMDD'),
                 'device', r.device, 'decks', '[]'::jsonb, 'players', r.players, 'len', 0, 'cards', r.cards, 'ok', 0, 'no', 0,
                 'is_test', c.is_test, 'src', r.src) order by r.at)
          from rows r join tf_couples c on c.id = r.cid), '[]'::jsonb),
      'votes', '[]'::jsonb,
      'questions', '[]'::jsonb,
      -- Хосуудын бичсэн хариулт (CEO 2026-12-08 «зүгээр харуул, туршилтын шат»). Сүүлийн 300 хариулт, нэр ба асуулттай.
      -- Имэйл = бүтэн хаяг (tf_members.email, 2026-12-08-нөөс), өмнө нь холбосон хүнд дахин нэвтрэх хүртэл далдалсан (s***@gmail.com).
      -- ⚠ Twofess-ийн нүүр хуудас, нууцлалын бодлого «хариултыг зөвхөн та хоёр харна» гэж амласан хэвээр.
      'answers', coalesce((
        select jsonb_agg(jsonb_build_object('cid', x.couple_id, 'pos', x.pos, 'q', x.q, 'name', x.name, 'a', x.a,
                                            'email', x.email_hint, 'at', x.created_at, 'is_test', x.is_test, 'ended', x.ended) order by x.created_at desc)
          from (select a.couple_id, a.pos, q.q, m.name, a.a, coalesce(m.email, m.email_hint) email_hint, a.created_at, c.is_test,
                       c.ended_at is not null ended
                  from tf_answers a
                  join tf_members m on m.id = a.member_id
                  join tf_couples c on c.id = a.couple_id
                  left join tf_questions q on q.pos = a.pos
                 order by a.created_at desc
                 limit 300) x), '[]'::jsonb),
      -- Бүртгүүлсэн хүмүүс (сүүлийн 300): нэр, имэйл, хос, хэзээ, сүүлд орсон, хариултын тоо.
      'members', coalesce((
        select jsonb_agg(jsonb_build_object('id', x.id, 'cid', x.couple_id, 'name', x.name, 'email', x.email,
                                            'at', x.created_at, 'seen', x.last_seen, 'n', x.n, 'is_test', x.is_test,
                                            'ended', x.ended, 'moved', x.moved) order by x.created_at desc)
          from (select m.id, m.couple_id, m.name, coalesce(m.email, m.email_hint) email, m.created_at, m.last_seen, c.is_test,
                       c.ended_at is not null ended, m.moved_to is not null moved,
                       (select count(*) from tf_answers a where a.member_id = m.id)::int n
                  from tf_members m join tf_couples c on c.id = m.couple_id
                 order by m.created_at desc
                 limit 300) x), '[]'::jsonb)
    )
  ));
end;
$$;

revoke all on games_admin, games_admin_sessions, games_admin_fails from public, anon, authenticated;
revoke all on sequence games_admin_fails_id_seq from public, anon, authenticated;
revoke all on function public.games_pw_hash(text, text) from public;
revoke all on function public.games_ip_hash() from public;
revoke all on function public.games_new_token() from public;
revoke all on function public.games_admin_state(json) from public;
revoke all on function public.games_admin_setup(json) from public;
revoke all on function public.games_admin_login(json) from public;
revoke all on function public.games_admin_logout(json) from public;
revoke all on function public.games_admin_stats(json) from public;
grant execute on function public.games_admin_state(json) to anon, authenticated;
grant execute on function public.games_admin_setup(json) to anon, authenticated;
grant execute on function public.games_admin_login(json) to anon, authenticated;
grant execute on function public.games_admin_logout(json) to anon, authenticated;
grant execute on function public.games_admin_stats(json) to anon, authenticated;

commit;

notify pgrst, 'reload schema';
