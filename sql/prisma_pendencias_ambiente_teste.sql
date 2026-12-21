create table public.prisma_teste_pendencias (
    id uuid primary key default gen_random_uuid(),
    titulo text not null check (char_length(btrim(titulo)) between 1 and 150),
    descricao text not null default '' check (char_length(descricao) <= 4000),
    criado_em timestamptz not null default now(),
    criado_por uuid not null,
    atualizado_em timestamptz not null default now(),
    atualizado_por uuid not null,
    atendido_em timestamptz,
    atendido_por uuid,
    versao integer not null default 1 check (versao > 0),
    check ((atendido_em is null) = (atendido_por is null))
);
create index prisma_teste_pendencias_abertas on public.prisma_teste_pendencias (criado_em,id)
where atendido_em is null;
alter table public.prisma_teste_pendencias enable row level security;
revoke all on public.prisma_teste_pendencias from public, anon, authenticated, service_role;
grant select,insert,update on public.prisma_teste_pendencias to service_role;

create view public.prisma_teste_pendencias_total with (security_invoker = true) as
select count(*) as total from public.prisma_teste_pendencias where atendido_em is null;
revoke all on public.prisma_teste_pendencias_total from public, anon, authenticated, service_role;
grant select on public.prisma_teste_pendencias_total to service_role;
notify pgrst, 'reload schema';
