-- ═════════════════════════════════════════════════════════════════════════
-- KITTERA · СЕРВЕРИЙН АЖИЛЛАГАА (2026-12-18, Mac-гүй удирдлага)
--
-- ops_deploy_log  tools/server_sync.py юу хэрэглэснийг бичнэ (applied, tested, failed, held, skipped, expired, baseline).
-- ops_health      server/healthcheck.sh 5 минут тутам төлвөө бичнэ (нэг мөр).
-- ops_status()    НИЙТИЙН: сүүлийн 40 хүргэлт + хяналтын төлөв. Claude серверт нэвтрэхгүйгээр харна:
--                   curl -sX POST https://api.kittera.com/rpc/ops_status -H 'Content-Type: application/json' \
--                        -H 'Prefer: params=single-object' -d '{}'
--                 GitHub-ийн uptime.yml цаг тутам үүнийг асууж, сервер бүхэлдээ унасныг мэдэгдэнэ.
-- Хүснэгтүүд anon-д ХААЛТТАЙ. Алдааны бичвэрийг server_sync.py ERROR мөр болгож, утгыг (…) болгон нууна.
-- Идемпотент. Сервер server_sync.py-аар өөрөө ажиллуулна.
-- ═════════════════════════════════════════════════════════════════════════
begin;

create table if not exists public.ops_deploy_log (
  id     bigserial primary key,
  at     timestamptz not null default now(),
  repo   text not null,
  sha    text not null,
  pr     text,
  file   text not null,
  kind   text not null,
  status text not null check (status in ('applied', 'tested', 'failed', 'held', 'skipped', 'expired', 'baseline')),
  detail text
);
create index if not exists ops_deploy_log_at on public.ops_deploy_log (at desc);
revoke all on public.ops_deploy_log from public, anon, authenticated;
revoke all on sequence public.ops_deploy_log_id_seq from public, anon, authenticated;

create table if not exists public.ops_health (
  id     int primary key default 1 check (id = 1),
  state  text not null,
  at     timestamptz not null default now(),
  detail text
);
revoke all on public.ops_health from public, anon, authenticated;

comment on table public.ops_deploy_log is 'tools/server_sync.py: GitHub-аас серверт юу хэрэглэснийг бичнэ (kittera-site/db/ops.sql)';
comment on table public.ops_health is 'server/healthcheck.sh: 5 минут тутмын хяналтын сүүлийн төлөв (нэг мөр)';

create or replace function public.ops_status(payload json default '{}'::json)
returns jsonb
language sql
stable
security definer
set search_path = public, pg_temp
as $$
  select jsonb_build_object(
    'health', (select jsonb_build_object(
                 'state', h.state,
                 'at', to_char(h.at at time zone 'Asia/Ulaanbaatar', 'YYYY-MM-DD"T"HH24:MI"+08"'),
                 'age_min', floor(extract(epoch from now() - h.at) / 60)::int)
                 from ops_health h where h.id = 1),
    'log', coalesce((select jsonb_agg(x order by x.id desc) from (
        select l.id, to_char(l.at at time zone 'Asia/Ulaanbaatar', 'YYYY-MM-DD"T"HH24:MI"+08"') as at,
               l.repo, left(l.sha, 7) as sha, l.pr, l.file, l.kind, l.status,
               left(regexp_replace(coalesce(l.detail, ''), '\(([^()]*)\)=\(([^()]*)\)', '(\1)=(…)', 'g'), 400) as detail
          from ops_deploy_log l order by l.id desc limit 40) x), '[]'::jsonb));
$$;

revoke all on function public.ops_status(json) from public;
grant execute on function public.ops_status(json) to anon, authenticated;
comment on function public.ops_status(json) is 'Нийтийн: сүүлийн 40 хүргэлт + серверийн хяналт (tools/server_sync.py, server/healthcheck.sh)';

commit;

notify pgrst, 'reload schema';
