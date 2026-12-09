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
      -- Хосууд (CEO 2026-12-08 «хосуудын бүртгэл болон түүх зөв харагдах»): сүүлд идэвхтэй 200 хос. Хос бүр: хоёр хүн
      -- (нэр, бүтэн имэйл, хэзээ, сүүлд орсон, хариултын тоо, мэдэгдэл, өмнөх/дараагийн хос), төлөв (хамт, ганцаараа, дууссан, хэн
      -- дуусгасан), дараалсан өдөр, асуулт бүрийн хариулт (түүх). Хосоо дуусгаад шинэ хос эхлүүлсэн хүн хос бүрт тусдаа мөртэй:
      -- from_cid = өмнөх хос, moved_cid = дараагийн хос. Бүртгэлээ устгасан хүний мэдээлэл үлдэхгүй (tf_delete_account).
      -- ⚠ Twofess-ийн нүүр хуудас, нууцлалын бодлого «хариултыг зөвхөн та хоёр харна» гэж амласан хэвээр (CEO «туршилтын шат»).
      'couples', coalesce((
        select jsonb_agg(x.j order by x.last_at desc)
          from (
            select greatest(c.created_at, coalesce(c.ended_at, c.created_at),
                            coalesce((select max(a.created_at) from tf_answers a where a.couple_id = c.id), c.created_at)) last_at,
                   jsonb_build_object(
                     'id', c.id, 'is_test', c.is_test, 'at', c.created_at, 'ended_at', c.ended_at,
                     'ended_by', (select e.name from tf_members e where e.id = c.ended_by),
                     'day', c.cur + 1, 'streak', k.streak, 'best', k.best, 'anniv', c.anniv,
                     'members', coalesce((select jsonb_agg(jsonb_build_object(
                         'id', m.id, 'name', m.name, 'email', coalesce(m.email, m.email_hint), 'at', m.created_at, 'seen', m.last_seen,
                         'n', (select count(*) from tf_answers a where a.member_id = m.id),
                         'push', exists (select 1 from tf_push p where p.member_id = m.id),
                         'google', exists (select 1 from tf_identities i where i.member_id = m.id),
                         'moved_cid', (select n.couple_id from tf_members n where n.id = m.moved_to),
                         'from_cid', (select o.couple_id from tf_members o where o.moved_to = m.id order by o.id desc limit 1)
                       ) order by m.created_at, m.id) from tf_members m where m.couple_id = c.id), '[]'::jsonb),
                     'history', coalesce((select jsonb_agg(jsonb_build_object('pos', h.pos, 'q', q.q, 'a', h.a) order by h.pos desc)
                         from (select a.pos, jsonb_agg(jsonb_build_object('mid', a.member_id, 'a', a.a, 'at', a.created_at)
                                                       order by a.created_at) a
                                 from tf_answers a where a.couple_id = c.id group by a.pos) h
                         left join tf_questions q on q.pos = h.pos), '[]'::jsonb),
                     -- Тоглох, хамтдаа (CEO 2026-12-08 «админд тоглоомын хариулт»): багц, «Хайртаа таа», хайрын хэлний тест,
                     -- болзооны санаа, сэтгэгдэл, сэтгэл хөдлөл. Санаа, тестийн ангилал Twofess апп-д (энд дугаар, түүхий сонголт л).
                     'packs', coalesce((select jsonb_agg(jsonb_build_object('pack', g.pack, 'title', pk.title, 'emoji', pk.emoji,
                                                                            'n', g.n, 'q', pq.q, 'a', g.a) order by g.last desc)
                         from (select pa.pack, pa.n, max(pa.created_at) last,
                                      jsonb_agg(jsonb_build_object('mid', pa.member_id, 'a', pa.a, 'at', pa.created_at) order by pa.created_at) a
                                 from tf_pack_a pa where pa.couple_id = c.id group by pa.pack, pa.n) g
                         left join tf_packs pk on pk.id = g.pack
                         left join tf_pack_q pq on pq.pack = g.pack and pq.n = g.n), '[]'::jsonb),
                     'quiz', coalesce((select jsonb_agg(jsonb_build_object('n', g.n, 'q', qq.q, 'opts', qq.opts, 'a', g.a) order by g.last desc)
                         from (select qa.n, max(qa.created_at) last,
                                      jsonb_agg(jsonb_build_object('mid', qa.member_id, 'self', qa.self, 'guess', qa.guess, 'at', qa.created_at)
                                                order by qa.created_at) a
                                 from tf_quiz_a qa where qa.couple_id = c.id group by qa.n) g
                         left join tf_quiz_q qq on qq.n = g.n), '[]'::jsonb),
                     'tests', coalesce((select jsonb_agg(jsonb_build_object('mid', ta.member_id, 'test', ta.test, 'ans', ta.ans, 'at', ta.created_at)
                                                         order by ta.created_at) from tf_test_a ta where ta.couple_id = c.id), '[]'::jsonb),
                     'dates', coalesce((select jsonb_agg(jsonb_build_object('idea', d.idea, 'mids', d.mids, 'at', d.last,
                                                         'done', exists (select 1 from tf_dates_done x where x.couple_id = c.id and x.idea = d.idea))
                                                         order by d.last desc)
                         from (select td.idea, jsonb_agg(td.member_id order by td.created_at) mids, max(td.created_at) last
                                 from tf_dates td where td.couple_id = c.id group by td.idea) d), '[]'::jsonb),
                     'comments', coalesce((select jsonb_agg(jsonb_build_object('k', cm.k, 'mid', cm.member_id, 'body', cm.body, 'at', cm.created_at)
                                                            order by cm.id) from tf_comments cm where cm.couple_id = c.id), '[]'::jsonb),
                     'reacts', coalesce((select jsonb_agg(jsonb_build_object('k', r.k, 'mid', r.member_id, 'emoji', r.emoji, 'at', r.created_at)
                                                          order by r.created_at) from tf_reacts r where r.couple_id = c.id), '[]'::jsonb)
                   ) j
              from tf_couples c cross join lateral tf_streak(c.id) k
             order by 1 desc
             limit 200) x), '[]'::jsonb),
      -- Шилжилтийн самбар (2026-12-09): бүртгүүлсэн → урьсан → хайрт нэгдсэн → хоёулаа эхний асуултад хариулсан → 7 хоногийн
      -- дараа хариулсаар. Хос бүр нэг мөр: [үүссэн өдөр (УБ), урьсан эсэх, нэгдсэн цаг, анх хоёулаа хариулсан цаг, сүүлд хоёулаа
      -- хариулсан цаг]. Урьсан = холбоосыг илгээсэн/хуулсан (tf_couples.invite_sent_at, 2026-12-09-нөөс), эсвэл хайрт нь нэгдсэн.
      -- Туршилтын хос, хосоо дуусгаад дахин эхлүүлсэн хүний шинэ хос (moved_to) ОРОХГҮЙ: шинэ бүртгэл биш.
      -- 6 дахь = хос үүссэн яг цаг (аудит 2026-12-09): «24 цагт нэгдсэн», «72 цагт хоёулаа хариулсан» хувийг бодоход.
      'funnel', coalesce((
        select jsonb_agg(jsonb_build_array(to_char((c.created_at at time zone 'Asia/Ulaanbaatar')::date, 'YYYY-MM-DD'),
                 c.invite_sent_at is not null or j.at is not null, j.at, f.first_at, f.last_at, c.created_at) order by c.id)
          from tf_couples c
          join lateral (select m.id from tf_members m where m.couple_id = c.id order by m.id limit 1) cr on true
          left join lateral (select m.created_at at from tf_members m where m.couple_id = c.id order by m.id offset 1 limit 1) j on true
          left join lateral (select min(z.t) first_at, max(z.t) last_at
                               from (select max(a.created_at) t from tf_answers a where a.couple_id = c.id
                                      group by a.pos having count(*) >= 2) z) f on true
         where not c.is_test and not exists (select 1 from tf_members o where o.moved_to = cr.id)), '[]'::jsonb),
      -- Бүртгүүлэхээс өмнөх алхам (2026-12-09): нэвтрээгүй хүн нүүр хуудас (home) эсвэл урилгын холбоос (join) нээсэн утас бүр:
      -- [анх орсон өдөр, home|join, асуултад хариулсан эсэх, бүртгүүлсэн эсэх (ижил утсаар tf_members үүссэн)].
      'visits', coalesce((
        select jsonb_agg(jsonb_build_array(to_char((v.at at time zone 'Asia/Ulaanbaatar')::date, 'YYYY-MM-DD'), v.kind,
                 exists (select 1 from tf_visits t where t.device = v.device and t.kind = case v.kind when 'home' then 'try' else 'joinans' end),
                 exists (select 1 from tf_members m where m.device = v.device and m.created_at >= v.at - interval '1 minute')) order by v.at)
          from tf_visits v where v.kind in ('home', 'join')), '[]'::jsonb),
      -- Бүртгүүлсэн хүмүүс (сүүлийн 300 мөр): нэр, имэйл, хос, хэзээ, сүүлд орсон, хариултын тоо. moved_to = шинэ хос дахь
      -- мөр нь (нэг хүний гинж): удирдлага гинжийг нэг хүн болгож харуулна.
      'members', coalesce((
        select jsonb_agg(jsonb_build_object('id', x.id, 'cid', x.couple_id, 'name', x.name, 'email', x.email,
                                            'at', x.created_at, 'seen', x.last_seen, 'n', x.n, 'is_test', x.is_test,
                                            'ended', x.ended, 'moved', x.moved_to is not null, 'moved_to', x.moved_to) order by x.created_at desc)
          from (select m.id, m.couple_id, m.name, coalesce(m.email, m.email_hint) email, m.created_at, m.last_seen, c.is_test,
                       c.ended_at is not null ended, m.moved_to,
                       (select count(*) from tf_answers a where a.member_id = m.id)::int n
                  from tf_members m join tf_couples c on c.id = m.couple_id
                 order by m.created_at desc
                 limit 300) x), '[]'::jsonb),
      -- Хайрын хэлний тест хэр ажиллаж байна (2026-12-09): туршилтын хос орохгүй. items = 30 асуулттай хувилбарын асуулт бүрт
      -- хэдэн хүн хариулсан (n), хоёр дахь талыг сонгосон (b). fit = «таарч байна уу». retake = дахин бөглөсөн (a одоо, p өмнө).
      -- guess = хайртынхаа гол төрлийг таасан (g) ба хайртын хариулт (a). Дүнг удирдлагын апп бодно.
      'love', jsonb_build_object(
        'items', coalesce((select jsonb_agg(jsonb_build_object('i', g.i, 'n', g.n, 'b', g.b) order by g.i)
            from (select s.i, count(*)::int n, sum((t.ans->>s.i)::int)::int b
                    from tf_test_a t join tf_couples c on c.id = t.couple_id and not c.is_test
                    cross join generate_series(0, 29) s(i)
                   where t.test = 'love' and jsonb_array_length(t.ans) = 30
                   group by s.i) g), '[]'::jsonb),
        'fit', (select jsonb_build_object('yes', count(*) filter (where t.fit = 1), 'part', count(*) filter (where t.fit = 2),
                                          'no', count(*) filter (where t.fit = 3))
                  from tf_test_a t join tf_couples c on c.id = t.couple_id and not c.is_test where t.test = 'love'),
        'retake', coalesce((select jsonb_agg(jsonb_build_object('a', t.ans, 'p', t.prev))
                  from tf_test_a t join tf_couples c on c.id = t.couple_id and not c.is_test
                 where t.test = 'love' and t.prev is not null), '[]'::jsonb),
        'guess', coalesce((select jsonb_agg(jsonb_build_object('g', t.guess, 'a', o.ans))
                  from tf_test_a t join tf_couples c on c.id = t.couple_id and not c.is_test
                  join tf_test_a o on o.member_id = tf_partner(t.member_id) and o.test = 'love'
                 where t.test = 'love' and t.guess is not null), '[]'::jsonb))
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
