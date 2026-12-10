-- Тест: db/games_admin_meowfess.sql. Бүгд ROLLBACK, өгөгдөл үлдэхгүй.
-- psql -v ON_ERROR_STOP=1 -f db/games_admin_meowfess_test.sql  →  «HQ ADMIN TESTS PASSED»
begin;
do $$
declare
  tok text := 'test-admin-token-' || md5(random()::text);
  r jsonb; id1 bigint; id2 bigint; id3 bigint; n integer;
  nrm text := '[[:space:][:punct:]«»“”„…–—]';
  sfx text := ' ' || substr(md5(random()::text), 1, 6);
  t1 text; t2 text; t3 text;
begin
  insert into games_admin_sessions (token_hash, expires_at) values (encode(sha256(convert_to(tok, 'UTF8')), 'hex'), now() + interval '1 hour');
  -- эрхгүй
  assert (games_admin_hq('{"token":"x"}'::json))->>'why' = 'auth', 'auth list';
  assert (games_admin_hq_save('{"token":"x","id":1,"status":"no"}'::json))->>'why' = 'auth', 'auth save';

  t1 := 'Тестийн асуулт хэр сайн бэ' || sfx || '?';
  t2 := 'Далайн эрэг тест' || sfx || ' | Уулын оргил тест';
  t3 := 'Хээр тал тест' || sfx || ' | Ой мод тест';
  insert into helchih_questions (t, l, q, norm, device, is_test) values ('q', 1, t1, lower(regexp_replace(t1, nrm, '', 'g')), 'testdev01', true) returning id into id1;
  insert into helchih_questions (t, l, q, norm, device, is_test) values ('a', 1, t2, lower(regexp_replace(t2, nrm, '', 'g')), 'testdev01', true) returning id into id2;
  insert into helchih_questions (t, l, q, norm, device, is_test) values ('a', 1, t3, lower(regexp_replace(t3, nrm, '', 'g')), 'testdev01', true) returning id into id3;

  r := games_admin_hq(json_build_object('token', tok));
  assert (r->>'ok')::boolean, 'list ok';
  assert exists (select 1 from jsonb_array_elements(r->'items') e where (e->>'id')::bigint = id1 and e->>'status' = 'new'
                 and (e->>'is_test')::boolean and e->>'q' = t1), 'list item';

  -- батлахад багц, түвшин заавал; буруу багц, статус
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'status', 'ok')))->>'why' = 'deck', 'deck required';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'status', 'ok', 'deck', 'friends')))->>'why' = 'deck', 'level required';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'status', 'ok', 'deck', 'nope', 'level', 1)))->>'why' = 'bad', 'bad deck';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'status', 'new')))->>'why' = 'bad', 'cannot set new';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', -1, 'status', 'no')))->>'why' = 'gone', 'gone';

  r := games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'status', 'ok', 'deck', 'friends', 'level', 2));
  assert (r->>'ok')::boolean, 'approve ' || r::text;
  assert (select status = 'ok' and deck = 'friends' and level = 2 and model = 'admin' and checked_at is not null
            from helchih_questions where id = id1), 'approved row';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'status', 'ok')))->>'why' = 'same', 'same';

  -- тоглоомд: зөвхөн батлагдсан, туршилтынх биш
  assert not exists (select 1 from jsonb_array_elements(helchih_community('{}'::json)) e where (e->>'id')::bigint = id1), 'test hidden from game';
  update helchih_questions set is_test = false where id = id1;
  assert exists (select 1 from jsonb_array_elements(helchih_community('{}'::json)) e
                  where (e->>'id')::bigint = id1 and e->>'d' = 'friends' and (e->>'l')::int = 2), 'approved in game';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'status', 'hidden')))->>'ok' = 'true', 'hide';
  assert not exists (select 1 from jsonb_array_elements(helchih_community('{}'::json)) e where (e->>'id')::bigint = id1), 'hidden gone from game';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'status', 'no')))->>'ok' = 'true', 'reject';

  -- AI шалгагч зөвхөн status='new'-г хөндөнө: удирдлагын шийдвэрийг дарахгүй
  update helchih_questions set status = 'ok' where id = id1 and status = 'new';
  get diagnostics n = row_count;
  assert n = 0, 'moderator keeps admin decision';

  -- бичвэр засах
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'q', 'Асуулт — зураастай байна уу?')))->>'why' = 'dash', 'dash';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'q', 'Асуулт www.test.mn байна уу?')))->>'why' = 'link', 'link';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'q', 'Богино')))->>'why' = 'len', 'len';
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'q', 'What is your favorite?')))->>'why' = 'lang', 'lang';
  r := games_admin_hq_save(json_build_object('token', tok, 'id', id1, 'q', '  Засварласан   тестийн асуулт' || sfx || ' уу?  '));
  assert (r->>'ok')::boolean, 'edit ' || r::text;
  assert (select q = 'Засварласан тестийн асуулт' || sfx || ' уу?' and norm = lower(regexp_replace(q, nrm, '', 'g'))
            from helchih_questions where id = id1), 'edit saved, norm updated';
  -- «А | Б»
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id2, 'q', 'Далай тэнгис ба уул')))->>'why' = 'ab', 'ab needed';
  r := games_admin_hq_save(json_build_object('token', tok, 'id', id2, 'q', 'Далай тэнгис' || sfx || '|Уулын орой'));
  assert (r->>'ok')::boolean, 'ab edit ' || r::text;
  assert (select q = 'Далай тэнгис' || sfx || ' | Уулын орой' from helchih_questions where id = id2), 'ab normalized';
  assert (select status = 'new' from helchih_questions where id = id2), 'text edit keeps new';
  -- давхардал
  assert (games_admin_hq_save(json_build_object('token', tok, 'id', id3, 'q', 'Далай тэнгис' || sfx || ' | Уулын орой')))->>'why' = 'dup', 'dup';

  raise notice 'HQ ADMIN TESTS PASSED';
end $$;
rollback;
