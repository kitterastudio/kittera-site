-- Тест: db/games_admin_twofess.sql (+ twofess репогийн twofess_qadmin.sql). Бүгд ROLLBACK, өгөгдөл үлдэхгүй.
-- psql -v ON_ERROR_STOP=1 -f db/games_admin_twofess_test.sql  →  «TF Q ADMIN TESTS PASSED»
begin;
do $$
declare tok text := 'test-admin-token-' || md5(random()::text); a jsonb; b jsonb; ta text; tb text; r jsonb; d jsonb; q0 text; cid bigint;
begin
  insert into games_admin_sessions (token_hash, expires_at) values (encode(sha256(convert_to(tok, 'UTF8')), 'hex'), now() + interval '1 hour');
  -- эрхгүй
  assert (games_admin_tf_q('{"token":"x"}'::json))->>'why' = 'auth', 'auth q';
  assert (games_admin_tf_q_save('{"token":"x","kind":"d","key":"0","q":"Шинэ асуулт байна уу?"}'::json))->>'why' = 'auth', 'auth save';
  -- хос: хоёулаа 0-д хариулна, реакц
  a := tf_create('{"name":"ТестА"}'::json); ta := a->>'token';
  b := tf_join(json_build_object('invite', a->>'invite', 'name', 'ТестБ')); tb := b->>'token';
  select couple_id into cid from tf_members where id = tf_auth(ta);
  perform tf_answer(json_build_object('token', ta, 'pos', 0, 'a', 'Арван тэмдэгт'));
  perform tf_answer(json_build_object('token', tb, 'pos', 0, 'a', 'Хорин тэмдэгттэй хариулт'));
  perform tf_react(json_build_object('token', tb, 'k', 'd0', 'e', '❤️'));
  r := games_admin_tf_q(json_build_object('token', tok));
  assert (r->>'ok')::boolean, 'ok';
  select e into d from jsonb_array_elements(r->'daily') e where (e->>'pos')::int = 0;
  assert (d->>'ans')::int >= 2 and (d->>'both')::int >= 1 and (d->>'hearts')::int >= 1, 'daily stats ' || d::text;
  assert jsonb_array_length(r->'quiz') > 0 and jsonb_array_length(r->'packs') > 0, 'quiz/packs';
  -- туршилтын хос тоологдохгүй
  update tf_couples set is_test = true where id = cid;
  assert (select (e->>'ans')::int from jsonb_array_elements((games_admin_tf_q(json_build_object('token', tok)))->'daily') e
           where (e->>'pos')::int = 0) = (d->>'ans')::int - 2, 'test excluded';
  update tf_couples set is_test = false where id = cid;
  -- алгасалт trigger-ээр бүртгэгдэнэ
  update tf_couples set skip_day = tf_today(), cur = cur + 1 where id = cid;
  assert exists (select 1 from tf_skips where couple_id = cid), 'skip logged';
  -- засвар
  select q into q0 from tf_questions where pos = 0;
  assert (games_admin_tf_q_save(json_build_object('token', tok, 'kind', 'd', 'key', '0', 'q', 'Богино')))->>'why' = 'len', 'len';
  assert (games_admin_tf_q_save(json_build_object('token', tok, 'kind', 'd', 'key', '0', 'q', '{n}-ийн хамгийн сайн тал юу вэ?')))->>'why' = 'name', 'name suffix';
  assert (games_admin_tf_q_save(json_build_object('token', tok, 'kind', 'd', 'key', '0', 'q', '{x} юу хийх дуртай вэ?')))->>'why' = 'name', 'other brace';
  assert (games_admin_tf_q_save(json_build_object('token', tok, 'kind', 'd', 'key', '0', 'q', q0)))->>'why' = 'same', 'same';
  assert (games_admin_tf_q_save(json_build_object('token', tok, 'kind', 'd', 'key', '99999', 'q', 'Олдохгүй асуулт уу?')))->>'why' = 'gone', 'gone';
  assert (games_admin_tf_q_save(json_build_object('token', tok, 'kind', 'd', 'key', '0', 'q', '  Та хоёр   анх хаана уулзсан бэ?  ', 'depth', 3)))->>'ok' = 'true', 'save d';
  assert (select q = 'Та хоёр анх хаана уулзсан бэ?' and depth = 3 and edited_at is not null from tf_questions where pos = 0), 'saved d';
  assert exists (select 1 from tf_q_edits where kind = 'd' and key = '0' and old_q = q0), 'history';
  -- асуултын файлын upsert зассаныг дарахгүй
  insert into tf_questions (pos, q) values (0, 'Файлын хуучин бичвэр байна уу?') on conflict (pos) do update set q = excluded.q where tf_questions.edited_at is null;
  assert (select q from tf_questions where pos = 0) = 'Та хоёр анх хаана уулзсан бэ?', 'file upsert kept edit';
  -- «Хэр сайн мэдэх вэ?»: сонголтын тоо солигдохгүй
  assert (games_admin_tf_q_save(json_build_object('token', tok, 'kind', 'z', 'key', (select min(n) from tf_quiz_q)::text,
          'q', 'Өглөөгөө юугаар эхэлдэг вэ?', 'opts', '["Кофе"]'::jsonb)))->>'why' = 'bad', 'opts count';
  assert (games_admin_tf_q_save(json_build_object('token', tok, 'kind', 'z', 'key', (select min(n) from tf_quiz_q)::text,
          'q', 'Өглөө хамгийн түрүүнд юу уудаг вэ?', 'opts', (select opts from tf_quiz_q order by n limit 1))))->>'ok' = 'true', 'save z';
  -- багц
  assert (games_admin_tf_q_save(json_build_object('token', tok, 'kind', 'p',
          'key', (select pack || '.' || n from tf_pack_q order by pack, n limit 1), 'q', 'Шинэчилсэн багцын асуулт уу?')))->>'ok' = 'true', 'save p';
  assert jsonb_array_length((games_admin_tf_q(json_build_object('token', tok)))->'edits') >= 3, 'edits list';
  raise notice 'TF Q ADMIN TESTS PASSED';
end $$;
rollback;
