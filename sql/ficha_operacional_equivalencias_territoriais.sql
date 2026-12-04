-- Migração aditiva aplicada ao projeto PRISMA-COI; sem alterações às tabelas existentes.
create table if not exists public.prisma_ficha_equivalencias_territoriais (
 fonte text not null check (fonte in ('matriculas','pressao','farol','geografia')),
 municipio text not null default 'TERESINA' check (municipio='TERESINA'),
 bairro text not null check (length(trim(bairro)) between 1 and 250),
 bairro_chave text not null check (length(trim(bairro_chave)) between 1 and 250),
 nome_alternativo text not null check (length(trim(nome_alternativo)) between 1 and 250),
 alternativa_chave text not null check (length(trim(alternativa_chave)) between 1 and 250),
 ator uuid not null,
 criado_em timestamptz not null default now(),
 primary key (fonte,municipio,alternativa_chave),
 check (bairro_chave<>alternativa_chave)
);
alter table public.prisma_ficha_equivalencias_territoriais enable row level security;
revoke all on public.prisma_ficha_equivalencias_territoriais from public, anon, authenticated;
grant select, insert, delete on public.prisma_ficha_equivalencias_territoriais to service_role;
notify pgrst, 'reload schema';