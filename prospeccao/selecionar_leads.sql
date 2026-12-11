-- Seleção de leads para o piloto de sites (estética, restaurante, academia) no Rio.
-- Rodar no pvmedserver e exportar para CSV:
--   docker compose exec -T db psql -U prospeccao -d prospeccao --csv -f - < selecionar_leads.sql > leads.csv
-- (ajuste "db" para o nome do serviço no docker-compose.yml)

SELECT
  e.cnpj,
  e.razao_social,
  e.nome_fantasia,
  e.cnae_principal,
  e.cnae_descricao,
  e.logradouro,
  e.numero,
  e.bairro,
  e.municipio,
  e.uf,
  e.telefone_1,
  e.telefone_2,
  e.email,
  e.email_dominio,
  e.data_abertura,
  e.mei,
  CASE
    WHEN e.cnae_principal IN ('9602501','9602502') THEN 'estetica'
    WHEN e.cnae_principal IN ('5611201','5611203','5611204','5611205') THEN 'restaurante'
    WHEN e.cnae_principal = '9313100' THEN 'academia'
  END AS ramo,
  -- e-mail gratuito = provavelmente não tem site
  e.email_dominio IN ('gmail.com','hotmail.com','outlook.com','yahoo.com','yahoo.com.br',
                      'live.com','bol.com.br','uol.com.br','terra.com.br','ig.com.br',
                      'icloud.com','msn.com','globo.com','oi.com.br') AS email_gratuito
FROM prospeccao.empresas e
WHERE e.uf = 'RJ'
  AND e.municipio = 'RIO DE JANEIRO'
  AND e.cnae_principal IN ('9602501','9602502',                    -- salão, estética
                           '5611201','5611203','5611204','5611205', -- restaurante, lanchonete, bar
                           '9313100')                              -- academia
  AND e.email IS NOT NULL
  AND NOT e.contato_terceiro          -- fora e-mail de contador/escritório e DDD de fora
  -- MEI incluído (o gerador pula MEI sem nome fantasia). Para tirar: AND NOT e.mei
  AND e.data_abertura < now() - interval '2 years'
  AND e.matriz_filial = 'MATRIZ'
ORDER BY random()
LIMIT 300;
