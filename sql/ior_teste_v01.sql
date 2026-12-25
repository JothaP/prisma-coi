-- IOR experimental, exclusivamente acesso backend, sem modificar o Farol.
create table public.ior_teste_reclamacoes (
    os_id text primary key,
    matricula text,
    emitido_em timestamptz not null,
    cidade text not null,
    bairro text not null,
    status text not null,
    servico text not null,
    latitude double precision,
    longitude double precision,
    atualizado_em timestamptz not null default now(),
    check (latitude is null or latitude between -90 and 90),
    check (longitude is null or longitude between -180 and 180)
);
create index ior_teste_rec_cidade_data on public.ior_teste_reclamacoes (cidade, emitido_em, os_id);
create index ior_teste_rec_bairro_data on public.ior_teste_reclamacoes (cidade, bairro, emitido_em);
alter table public.ior_teste_reclamacoes enable row level security;
revoke all on table public.ior_teste_reclamacoes from public, anon, authenticated;
grant select, insert, update on table public.ior_teste_reclamacoes to service_role;
