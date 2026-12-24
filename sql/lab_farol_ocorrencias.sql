-- Uma versão por dia operacional. Atualização condicional evita concorrência
-- entre reconciliação do mapa, edição de fichas e consolidação de vínculos.
create table public.lab_farol_ocorrencias (
    dia date primary key,
    revisao bigint not null check (revisao > 0),
    fichas jsonb not null check (jsonb_typeof(fichas) = 'object')
);
alter table public.lab_farol_ocorrencias enable row level security;
revoke all on public.lab_farol_ocorrencias from public, anon, authenticated, service_role;
grant select,insert,update on public.lab_farol_ocorrencias to service_role;
notify pgrst,'reload schema';
