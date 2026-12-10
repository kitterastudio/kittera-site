-- Meowfess: тоглогчдын нэмсэн асуултыг удирдлагаас шалгах (2026-12-10, CEO «асуулт батлах хэсгийг хий»).
-- Хүснэгт helchih_questions нь meowfess репогийн db/helchih_community.sql-д. Тоглоомд зөвхөн status='ok' (багц, түвшинтэй)
-- асуулт гарна (helchih_community). Өмнө нь батлах газар байгаагүй: AI шалгагч (meowfess tools/helchih_moderate.py)
-- серверт суугаагүй, гараар SQL бичихээс өөр арга алга байв.
-- Ажиллуулах: ssh … 'cd /opt/games && docker compose exec -T db psql -U games -d games -v ON_ERROR_STOP=1' < db/games_admin_meowfess.sql
-- Тест: db/games_admin_meowfess_test.sql (бүгд ROLLBACK).
begin;

-- Жагсаалт: сүүлийн 1000 асуулт, шинэ нь эхэнд. Батлагдсан картын тоглогчдын үнэлгээ (гоё/муу, олны саналаар нуугдсан эсэх).
create or replace function public.games_admin_hq(payload json)
returns jsonb language plpgsql stable security definer set search_path = public, pg_temp as $$
declare v_tok text;
begin
  begin v_tok := payload->>'token'; exception when others then v_tok := ''; end;
  if not games_admin_ok(v_tok) then return jsonb_build_object('ok', false, 'why', 'auth'); end if;
  return jsonb_build_object('ok', true, 'items', coalesce((
    select jsonb_agg(jsonb_build_object('id', q.id, 'at', q.created_at, 't', q.t, 'l', q.l, 'q', q.q, 'sec', q.sec,
             'status', q.status, 'deck', q.deck, 'level', q.level, 'reason', q.reason, 'model', q.model,
             'checked_at', q.checked_at, 'is_test', q.is_test,
             'up', coalesce(s.up, 0), 'down', coalesce(s.down, 0), 'hide', coalesce(s.hide, false)) order by q.id desc)
      from (select * from helchih_questions order by id desc limit 1000) q
      left join helchih_card_scores s on s.card = 'cm-' || q.id), '[]'::jsonb));
end $$;

-- Шийдвэр: status ok (багц, түвшин заавал) | no | hold | hidden. Бичвэрийг засаж болно (тоглоомд илгээхтэй ижил шалгуур,
-- нэмээд урт зураасгүй). model = 'admin' → AI шалгагч (зөвхөн status='new'-г хөндөнө) дахин дарж бичихгүй.
create or replace function public.games_admin_hq_save(payload json)
returns jsonb language plpgsql volatile security definer set search_path = public, pg_temp as $$
declare
  p jsonb; r helchih_questions; v_id bigint; v_st text; v_deck text; v_lv integer; v_q text; v_a text; v_b text; v_norm text;
begin
  begin p := payload::jsonb; exception when others then p := null; end;
  if p is null or jsonb_typeof(p) <> 'object' then return jsonb_build_object('ok', false, 'why', 'bad'); end if;
  if not games_admin_ok(p->>'token') then return jsonb_build_object('ok', false, 'why', 'auth'); end if;
  begin v_id := (p->>'id')::bigint; exception when others then return jsonb_build_object('ok', false, 'why', 'bad'); end;
  select * into r from helchih_questions where id = v_id for update;
  if not found then return jsonb_build_object('ok', false, 'why', 'gone'); end if;

  -- Статусгүй хүсэлт (зөвхөн бичвэр засах) одоогийн статусыг хэвээр үлдээнэ, «new» ч байж болно. «new» руу буцаахгүй.
  v_st := coalesce(p->>'status', r.status);
  if p ? 'status' and v_st not in ('ok', 'no', 'hold', 'hidden') then return jsonb_build_object('ok', false, 'why', 'bad'); end if;
  v_deck := case when p ? 'deck' then nullif(p->>'deck', '') else r.deck end;
  if v_deck is not null and v_deck not in ('friends', 'new', 'work', 'couple', 'family', 'old', 'men', 'girls', 'hot') then
    return jsonb_build_object('ok', false, 'why', 'bad');
  end if;
  v_lv := case when p ? 'level' then case p->>'level' when '1' then 1 when '2' then 2 when '3' then 3 end else r.level end;
  if v_st = 'ok' and (v_deck is null or v_lv is null) then return jsonb_build_object('ok', false, 'why', 'deck'); end if;

  v_q := r.q;
  if p ? 'q' then
    v_q := btrim(regexp_replace(coalesce(p->>'q', ''), '\s+', ' ', 'g'));
    if r.t = 'a' then
      if position('|' in v_q) = 0 then return jsonb_build_object('ok', false, 'why', 'ab'); end if;
      v_a := btrim(split_part(v_q, '|', 1));
      v_b := btrim(substr(v_q, position('|' in v_q) + 1));
      if v_a = '' or v_b = '' or position('|' in v_b) > 0 or char_length(v_a) > 60 or char_length(v_b) > 60 then
        return jsonb_build_object('ok', false, 'why', 'ab');
      end if;
      v_q := v_a || ' | ' || v_b;
    end if;
    if char_length(v_q) < 8 or char_length(v_q) > 140 then return jsonb_build_object('ok', false, 'why', 'len'); end if;
    if v_q ~ '[—–]' then return jsonb_build_object('ok', false, 'why', 'dash'); end if;
    if v_q !~ '[А-Яа-яЁёӨөҮү]{3}' then return jsonb_build_object('ok', false, 'why', 'lang'); end if;
    if v_q ~* '(https?:|www\.|\.(com|mn|net|org|io)\M|@|[0-9][0-9 -]{6,}[0-9])' then
      return jsonb_build_object('ok', false, 'why', 'link');
    end if;
  end if;
  v_norm := lower(regexp_replace(v_q, '[[:space:][:punct:]«»“”„…–—]', '', 'g'));
  if v_norm <> r.norm and exists (select 1 from helchih_questions where t = r.t and norm = v_norm and id <> r.id) then
    return jsonb_build_object('ok', false, 'why', 'dup');
  end if;
  if v_st = r.status and v_deck is not distinct from r.deck and v_lv is not distinct from r.level and v_q = r.q then
    return jsonb_build_object('ok', false, 'why', 'same');
  end if;

  update helchih_questions
     set status = v_st, deck = v_deck, level = v_lv, q = v_q, norm = v_norm, model = 'admin', checked_at = now()
   where id = v_id;
  return jsonb_build_object('ok', true);
exception when others then
  return jsonb_build_object('ok', false, 'why', 'err');
end $$;

revoke all on function public.games_admin_hq(json) from public;
revoke all on function public.games_admin_hq_save(json) from public;
grant execute on function public.games_admin_hq(json) to anon, authenticated;
grant execute on function public.games_admin_hq_save(json) to anon, authenticated;

commit;

notify pgrst, 'reload schema';
