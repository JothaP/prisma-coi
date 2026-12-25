-- O estado operacional é substituído atomicamente, com controle de revisão.
create table public.prisma_m9_direcionamento (
    id smallint primary key check (id=1),
    revisao bigint not null default 0,
    geracao bigint not null default 0,
    municipios jsonb not null default '{}'::jsonb check (jsonb_typeof(municipios)='object'),
    autor uuid references public.prisma_perfis(id) on delete set null,
    atualizado_em timestamptz not null default now()
);
insert into public.prisma_m9_direcionamento(id) values (1);
alter table public.prisma_m9_direcionamento enable row level security;
revoke all on public.prisma_m9_direcionamento from public,anon,authenticated,service_role;
grant select,update on public.prisma_m9_direcionamento to service_role;

-- A central global não recebe textos, identificadores de usuários ou histórico.
create view public.prisma_m9_sinais with (security_invoker=true) as
select d.geracao, coalesce((
    select jsonb_object_agg(c.key,(
        select jsonb_agg(jsonb_build_object('Bairro',p->>'Bairro','Status',p->>'Status',
            'Atualização',p->>'Atualização','_base',p->'_base'))
        from jsonb_array_elements(c.value) p
    )) from jsonb_each(d.municipios) c where jsonb_array_length(c.value)>0
),'{}'::jsonb) as sinais from public.prisma_m9_direcionamento d where d.id=1;
revoke all on public.prisma_m9_sinais from public,anon,authenticated;
grant select on public.prisma_m9_sinais to service_role;
notify pgrst,'reload schema';
