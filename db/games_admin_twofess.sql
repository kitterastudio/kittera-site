-- Удирдлага: Twofess-ийн асуулт засах ба асуулт бүрийн статистик (2026-12-09, CEO «асуултыг хаана засах, статистик харах»).
-- twofess репогийн db/twofess_qadmin.sql-ийн ДАРАА, Kittera-гийн серверийн DB-д гараар ажиллуулна. Идемпотент.
--  · games_admin_tf_q {token} → {ok, daily[], packs[], quiz[], edits[], couples}
--      daily: pos, q, depth, cohab, edited, ans (хариулсан хүн), both (хоёулаа хариулсан хос), len (дундаж урт),
--             skips («Өөр асуулт»), hearts (реакц), cmts (сэтгэгдэл). Туршилтын хос (is_test) тоологдохгүй.
--  · games_admin_tf_q_save {token, kind d|p|z, key, q, depth?, opts?} → {ok} | why: auth · bad · len · name · gone · same
--      Бичвэр 8–200 тэмдэгт. {n} (хайртын нэр) зөвхөн нэрийн тийн ялгалгүй: «{n}-ийн», «{n}д» гэх мэт нөхцөл залгахгүй.
--      Засвар бүр tf_q_edits-д хуучин, шинэ бичвэртэй үлдэнэ; edited_at тавигдаж асуултын файл дахин ажиллахад дарагдахгүй.
--      pos, n, багцын дараалал ХЭЗЭЭ Ч солигдохгүй (хариултууд түүгээр холбогддог).
begin;

create or replace function public.games_admin_ok(p_tok text)
returns boolean language sql stable security definer set search_path = public, pg_temp as $$
  select coalesce(p_tok, '') <> '' and exists (
    select 1 from games_admin_sessions
     where token_hash = encode(sha256(convert_to(p_tok, 'UTF8')), 'hex') and expires_at > now())
$$;

create or replace function public.games_admin_tf_q(payload json)
returns jsonb language plpgsql stable security definer set search_path = public, pg_temp as $$
declare v_tok text;
begin
  begin v_tok := payload->>'token'; exception when others then v_tok := ''; end;
  if not games_admin_ok(v_tok) then return jsonb_build_object('ok', false, 'why', 'auth'); end if;
  return jsonb_build_object('ok', true,
    'couples', (select count(*) from tf_couples where not is_test),
    'daily', coalesce((
      with a as (
        select x.pos, count(*) ans, avg(char_length(x.a))::numeric(6,1) len
          from tf_answers x join tf_couples c on c.id = x.couple_id and not c.is_test group by x.pos),
      b as (
        select y.pos, count(*) both_n from (
          select x.pos, x.couple_id from tf_answers x join tf_couples c on c.id = x.couple_id and not c.is_test
           group by x.pos, x.couple_id having count(*) >= 2) y group by y.pos),
      s as (select k.pos, count(*) n from tf_skips k join tf_couples c on c.id = k.couple_id and not c.is_test group by k.pos),
      r as (select substr(x.k, 2)::int pos, count(*) n from tf_reacts x join tf_couples c on c.id = x.couple_id and not c.is_test
             where x.k ~ '^d[0-9]{1,5}$' group by 1),
      m as (select substr(x.k, 2)::int pos, count(*) n from tf_comments x join tf_couples c on c.id = x.couple_id and not c.is_test
             where x.k ~ '^d[0-9]{1,5}$' group by 1)
      select jsonb_agg(jsonb_build_object(
               'pos', q.pos, 'q', q.q, 'depth', q.depth, 'cohab', q.cohab, 'edited', q.edited_at is not null,
               'ans', coalesce(a.ans, 0), 'both', coalesce(b.both_n, 0), 'len', a.len,
               'skips', coalesce(s.n, 0), 'hearts', coalesce(r.n, 0), 'cmts', coalesce(m.n, 0)) order by q.pos)
        from tf_questions q left join a on a.pos = q.pos left join b on b.pos = q.pos left join s on s.pos = q.pos
        left join r on r.pos = q.pos left join m on m.pos = q.pos), '[]'::jsonb),
    'packs', coalesce((
      select jsonb_agg(jsonb_build_object('pack', p.id, 'title', p.title, 'emoji', p.emoji, 'n', q.n, 'q', q.q,
               'edited', q.edited_at is not null,
               'ans', (select count(*) from tf_pack_a x join tf_couples c on c.id = x.couple_id and not c.is_test
                        where x.pack = q.pack and x.n = q.n)) order by p.sort, p.id, q.n)
        from tf_pack_q q join tf_packs p on p.id = q.pack), '[]'::jsonb),
    'quiz', coalesce((
      select jsonb_agg(jsonb_build_object('n', q.n, 'q', q.q, 'opts', q.opts, 'edited', q.edited_at is not null,
               'ans', (select count(*) from tf_quiz_a x join tf_couples c on c.id = x.couple_id and not c.is_test where x.n = q.n))
               order by q.n)
        from tf_quiz_q q), '[]'::jsonb),
    'edits', coalesce((
      select jsonb_agg(jsonb_build_object('kind', e.kind, 'key', e.key, 'old', e.old_q, 'new', e.new_q, 'at', e.at) order by e.id desc)
        from (select * from tf_q_edits order by id desc limit 40) e), '[]'::jsonb));
end $$;

create or replace function public.games_admin_tf_q_save(payload json)
returns jsonb language plpgsql security definer set search_path = public, pg_temp as $$
declare p jsonb; v_kind text; v_key text; v_q text; v_d int; v_o jsonb; r record; v_pack text; v_n int;
begin
  begin p := payload::jsonb; exception when others then p := null; end;
  if p is null or jsonb_typeof(p) <> 'object' then return jsonb_build_object('ok', false, 'why', 'bad'); end if;
  if not games_admin_ok(p->>'token') then return jsonb_build_object('ok', false, 'why', 'auth'); end if;
  v_kind := p->>'kind'; v_key := coalesce(p->>'key', '');
  v_q := btrim(regexp_replace(coalesce(p->>'q', ''), '\s+', ' ', 'g'));
  if char_length(v_q) not between 8 and 200 then return jsonb_build_object('ok', false, 'why', 'len'); end if;
  -- {n}-ээс өөр хаалт, эсвэл {n}-д нөхцөл залгасан бол татгалзана.
  if regexp_replace(v_q, '\{n\}', '', 'g') ~ '[{}]' or v_q ~* '\{n\}[-а-яөүёa-z]' then
    return jsonb_build_object('ok', false, 'why', 'name');
  end if;
  if v_kind = 'd' then
    if v_key !~ '^[0-9]{1,5}$' then return jsonb_build_object('ok', false, 'why', 'bad'); end if;
    v_d := case when (p->>'depth') ~ '^[123]$' then (p->>'depth')::int end;
    select * into r from tf_questions where pos = v_key::int for update;
    if not found then return jsonb_build_object('ok', false, 'why', 'gone'); end if;
    v_d := coalesce(v_d, r.depth);
    if r.q = v_q and r.depth = v_d then return jsonb_build_object('ok', false, 'why', 'same'); end if;
    update tf_questions set q = v_q, depth = v_d, edited_at = now() where pos = r.pos;
    insert into tf_q_edits (kind, key, old_q, new_q, old_x, new_x) values ('d', v_key, r.q, v_q, to_jsonb(r.depth), to_jsonb(v_d));
  elsif v_kind = 'p' then
    if v_key !~ '^[a-z0-9_]{2,20}\.[0-9]{1,4}$' then return jsonb_build_object('ok', false, 'why', 'bad'); end if;
    v_pack := split_part(v_key, '.', 1); v_n := split_part(v_key, '.', 2)::int;
    select * into r from tf_pack_q where pack = v_pack and n = v_n for update;
    if not found then return jsonb_build_object('ok', false, 'why', 'gone'); end if;
    if r.q = v_q then return jsonb_build_object('ok', false, 'why', 'same'); end if;
    update tf_pack_q set q = v_q, edited_at = now() where pack = v_pack and n = v_n;
    insert into tf_q_edits (kind, key, old_q, new_q) values ('p', v_key, r.q, v_q);
  elsif v_kind = 'z' then
    if v_key !~ '^[0-9]{1,4}$' then return jsonb_build_object('ok', false, 'why', 'bad'); end if;
    select * into r from tf_quiz_q where n = v_key::int for update;
    if not found then return jsonb_build_object('ok', false, 'why', 'gone'); end if;
    v_o := p->'opts';
    if v_o is null then v_o := r.opts; end if;
    -- Сонголтын ТОО солигдохгүй (өгсөн хариултууд дугаараар холбогддог), зөвхөн бичвэр.
    if jsonb_typeof(v_o) <> 'array' or jsonb_array_length(v_o) <> jsonb_array_length(r.opts)
       or exists (select 1 from jsonb_array_elements(v_o) e
                   where jsonb_typeof(e) <> 'string' or char_length(btrim(e #>> '{}')) not between 1 and 40) then
      return jsonb_build_object('ok', false, 'why', 'bad');
    end if;
    select jsonb_agg(to_jsonb(btrim(e #>> '{}'))) into v_o from jsonb_array_elements(v_o) e;
    if r.q = v_q and r.opts = v_o then return jsonb_build_object('ok', false, 'why', 'same'); end if;
    update tf_quiz_q set q = v_q, opts = v_o, edited_at = now() where n = r.n;
    insert into tf_q_edits (kind, key, old_q, new_q, old_x, new_x) values ('z', v_key, r.q, v_q, r.opts, v_o);
  else
    return jsonb_build_object('ok', false, 'why', 'bad');
  end if;
  return jsonb_build_object('ok', true);
exception when others then
  return jsonb_build_object('ok', false, 'why', 'err');
end $$;

revoke all on function public.games_admin_ok(text) from public, anon, authenticated;
revoke all on function public.games_admin_tf_q(json) from public;
revoke all on function public.games_admin_tf_q_save(json) from public;
grant execute on function public.games_admin_tf_q(json) to anon, authenticated;
grant execute on function public.games_admin_tf_q_save(json) to anon, authenticated;
commit;

notify pgrst, 'reload schema';
