#!/usr/bin/env python3
"""
Gera as prévias de site e publica no Supabase (custo zero: só template + dados da
Receita, sem IA). Cada prévia vira uma linha na tabela "previas" e fica no ar em
https://saffier.cc/p/<slug>, servida pela página única p/index.php.

Uso:
  python gerar_sites.py leads.csv --conferir          # só gera HTML local para olhar (não publica)
  python gerar_sites.py leads.csv --publicar          # publica no Supabase e monta a fila de envio
  python gerar_sites.py leads.csv --publicar --limite 40

A chave secreta do Supabase (sb_secret_...) NÃO fica em arquivo: o script lê a
variável de ambiente SAFFIER_SUPABASE_SECRET ou pergunta na hora.

Saída:
  saida/fila_envio.csv          -> usado pelo enviar.py
  saida/conferir/<slug>.html    -> com --conferir, para abrir no navegador
"""
from __future__ import annotations

import argparse
import csv
import getpass
import hashlib
import html
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import config

PASTA = Path(__file__).resolve().parent
TEMPLATES = PASTA.parent / "p" / "templates"
SAIDA = PASTA / "saida"

# ------------------------------------------------------------------ conteúdo por CNAE
SERVICOS = {
    "9602501": ["Corte e escova", "Coloração e mechas", "Tratamentos capilares",
                "Manicure e pedicure", "Design de sobrancelhas", "Penteados para eventos"],
    "9602502": ["Limpeza de pele", "Drenagem linfática", "Massagem relaxante",
                "Depilação", "Design de sobrancelhas", "Tratamentos faciais"],
    "5611201": ["Almoço executivo", "Pratos à la carte", "Sobremesas da casa",
                "Pedidos para viagem", "Reservas para grupos"],
    "5611203": ["Lanches feitos na hora", "Sucos naturais", "Salgados",
                "Café da manhã", "Pedidos para viagem"],
    "5611204": ["Petiscos", "Chope e drinks", "Porções para dividir",
                "Happy hour", "Reservas para grupos"],
    "5611205": ["Petiscos", "Chope e drinks", "Música ao vivo",
                "Porções para dividir", "Reservas para grupos"],
    "9313100": ["Musculação", "Treino funcional", "Aulas coletivas",
                "Avaliação física", "Acompanhamento dos professores", "Planos mensais"],
}

TITULOS = {
    "estetica": ["Cuidado que aparece no espelho.",
                 "Seu momento de cuidado {em_bairro}.",
                 "Beleza feita com calma e atenção."],
    "restaurante": ["Comida de verdade {em_bairro}.",
                    "Mesa posta desde {ano}.",
                    "Pode vir com fome."],
    "academia": ["Treino sério {em_bairro}.",
                 "Mais forte a cada semana.",
                 "Comece hoje. A gente acompanha."],
}

TITULOS["sushi"] = ["Sushi fresco {em_bairro}.", "Peça agora, chega rapidinho.", "Combinados feitos na hora."]
TITULOS["servicos"] = ["(definido por CNAE)"]

INTRO = {
    "estetica": "Atendimento com hora marcada, produtos de qualidade e uma equipe que escuta o que você quer antes de começar.",
    "restaurante": "Cozinha caprichada, preço justo e aquele atendimento de quem conhece os clientes pelo nome.",
    "academia": "Equipamentos para todo nível, professores no salão e um plano que cabe na sua rotina.",
}

INTRO_SUSHI = "Peixe selecionado, arroz no ponto e combinados montados na hora. Peça pelo WhatsApp ou venha comer aqui."

SOBRE = {
    "estetica": "{nome} atende {em_bairro} desde {ano}. Cada cliente sai daqui com o resultado combinado, sem pressa e sem surpresa.",
    "restaurante": "{nome} está {em_bairro} desde {ano}. A receita é simples: ingrediente bom, cozinha limpa e gente que gosta de receber.",
    "academia": "{nome} treina gente {em_bairro} desde {ano}. Aqui ninguém fica perdido: a equipe monta seu treino e acompanha a evolução.",
}

# ---------- Sushi / japonês: mesmo CNAE de restaurante, identificado pelo nome fantasia
SUSHI_RE = re.compile(r"sushi|temaki|japon|oriental|nikkei|sashimi|poke|yakisoba|niguiri|uramaki|hossomaki", re.I)
SERVICOS_SUSHI = ["Combinados", "Temakis", "Hot rolls", "Sashimis e niguiris", "Pratos quentes", "Delivery"]

# ---------- Serviços profissionais (template "servicos"): conteúdo por CNAE
# servicos = (nome, descrição curta). Textos são sugestões genéricas, sem prometer resultado.
PROFISSOES = {
    "6920601": {
        "rotulo": "Contabilidade", "fotos": "contabilidade",
        "titulos": ["Contabilidade sem complicação para a sua empresa.",
                    "Sua empresa em dia, sem dor de cabeça.",
                    "Contabilidade próxima, que responde rápido."],
        "intro": "Cuidamos da contabilidade, dos impostos e da folha para você focar no que faz a sua empresa crescer.",
        "servicos_titulo": "Tudo o que a sua empresa precisa em um só lugar.",
        "servicos_lead": "Do MEI à empresa com funcionários, a gente cuida da rotina contábil e fiscal.",
        "servicos": [("Abertura de empresa", "Do CNPJ ao alvará, com o enquadramento certo desde o início."),
                     ("Contabilidade mensal", "Balancetes, livros e demonstrativos em dia, sem correria no fim do mês."),
                     ("Impostos e obrigações", "Apuração, guias e entregas no prazo para evitar multa."),
                     ("Folha de pagamento", "Admissões, férias, rescisões e encargos calculados corretamente."),
                     ("MEI e Simples Nacional", "Orientação para crescer no regime certo, sem pagar imposto a mais."),
                     ("Imposto de Renda", "Declaração de pessoa física para sócios e clientes.")],
        "faq": [("Atendem empresas de qualquer porte?", "Sim. A gente atende desde MEI até empresas com equipe e faturamento maior. A proposta é feita de acordo com a sua realidade."),
                ("Posso trocar de contador no meio do ano?", "Pode. A transição é organizada junto com o contador anterior, sem parar a rotina da empresa."),
                ("Como é o atendimento no dia a dia?", "Por WhatsApp, e-mail e reuniões quando precisar. Você fala direto com a equipe que cuida da sua empresa.")],
        "sobre": "{nome} atende empresas {em_bairro} desde {ano}. A ideia é simples: contabilidade organizada, prazos cumpridos e um contato que responde quando você precisa.",
    },
    "6920602": {
        "rotulo": "Consultoria contábil e tributária", "fotos": "contabilidade",
        "titulos": ["Impostos planejados, sem pagar a mais.",
                    "Decisões tributárias com segurança.",
                    "Consultoria tributária para empresas que querem crescer."],
        "intro": "Análise tributária, auditoria e consultoria para a sua empresa reduzir riscos e tomar decisões com números confiáveis.",
        "servicos_titulo": "Consultoria para decidir com segurança.",
        "servicos_lead": "Olhamos os números da sua empresa com cuidado para encontrar riscos e oportunidades.",
        "servicos": [("Planejamento tributário", "Comparação entre regimes para escolher o mais vantajoso."),
                     ("Revisão de impostos", "Conferência do que foi pago para identificar erros e excessos."),
                     ("Auditoria contábil", "Verificação independente das demonstrações da empresa."),
                     ("Recuperação de créditos", "Levantamento de valores que podem ser recuperados."),
                     ("Consultoria fiscal", "Orientação nas dúvidas do dia a dia sobre tributos."),
                     ("Relatórios gerenciais", "Números claros para apoiar as decisões da diretoria.")],
        "faq": [("Para que tipo de empresa faz sentido?", "Para empresas que querem revisar o regime tributário, entender os custos com impostos ou passar por auditoria."),
                ("Vocês substituem o meu contador?", "Não necessariamente. A consultoria pode trabalhar junto com a contabilidade que a empresa já tem."),
                ("Como começa o trabalho?", "Com uma conversa para entender a empresa. Depois enviamos uma proposta com escopo, prazo e valor.")],
        "sobre": "{nome} atua {em_bairro} desde {ano}, ajudando empresas a entender e organizar a parte tributária com clareza.",
    },
    "7020400": {
        "rotulo": "Consultoria empresarial", "fotos": "consultoria",
        "titulos": ["Sua empresa mais organizada e lucrativa.",
                    "Gestão clara para crescer com segurança.",
                    "Consultoria prática, do diagnóstico ao resultado."],
        "intro": "Ajudamos empresas a organizar processos, finanças e equipe, com um plano de ação que cabe na rotina.",
        "servicos_titulo": "Onde a gente pode ajudar.",
        "servicos_lead": "Cada empresa tem um ponto de partida. O trabalho começa entendendo o seu.",
        "servicos": [("Diagnóstico da empresa", "Um retrato claro de onde a empresa está e do que trava o crescimento."),
                     ("Processos", "Rotinas mais simples, com menos retrabalho e mais controle."),
                     ("Gestão financeira", "Fluxo de caixa, custos e preços organizados."),
                     ("Planejamento estratégico", "Metas e prioridades definidas para os próximos meses."),
                     ("Gestão de pessoas", "Papéis claros, indicadores e acompanhamento da equipe."),
                     ("Acompanhamento", "Reuniões periódicas para ajustar o plano e medir o avanço.")],
        "faq": [("Quanto tempo dura uma consultoria?", "Depende do objetivo. Há projetos pontuais de poucas semanas e acompanhamentos mensais."),
                ("Atendem empresas pequenas?", "Sim. O trabalho é ajustado ao tamanho e ao momento da empresa."),
                ("Como é a primeira conversa?", "Sem compromisso. Você conta o desafio e a gente explica como pode ajudar.")],
        "sobre": "{nome} trabalha com empresas {em_bairro} desde {ano}, sempre com foco em soluções práticas e acompanhamento de perto.",
    },
    "7112000": {
        "rotulo": "Engenharia", "fotos": "projetos",
        "titulos": ["Projetos e laudos com responsabilidade técnica.",
                    "Engenharia para tirar sua obra do papel.",
                    "Do projeto à regularização, com segurança."],
        "intro": "Projetos, laudos e acompanhamento técnico para obras, reformas e regularizações.",
        "servicos_titulo": "Serviços de engenharia.",
        "servicos_lead": "Soluções técnicas para residências, comércios e empresas.",
        "servicos": [("Projetos", "Projetos técnicos desenvolvidos de acordo com as normas."),
                     ("Laudos técnicos", "Avaliações e vistorias com documentação completa."),
                     ("Regularização", "Apoio na legalização de imóveis e obras junto aos órgãos."),
                     ("Acompanhamento de obra", "Visitas técnicas para garantir a execução correta."),
                     ("Orçamentos", "Levantamento de custos e quantitativos para planejar a obra."),
                     ("Documentação técnica", "Emissão da documentação de responsabilidade técnica.")],
        "faq": [("Atendem obras pequenas e reformas?", "Sim. Atendemos desde reformas residenciais até projetos maiores."),
                ("Fazem visita antes do orçamento?", "Quando necessário, sim. Combinamos a visita na primeira conversa."),
                ("Quanto tempo leva um laudo?", "Depende do tipo de laudo e do imóvel. O prazo é informado na proposta.")],
        "sobre": "{nome} atua {em_bairro} desde {ano}, com projetos e serviços técnicos feitos com cuidado e responsabilidade.",
    },
    "7111100": {
        "rotulo": "Arquitetura", "fotos": "projetos",
        "titulos": ["Espaços pensados para o jeito que você vive.",
                    "Arquitetura que une beleza e funcionalidade.",
                    "Do primeiro esboço à obra pronta."],
        "intro": "Projetos de arquitetura e interiores para casas, apartamentos e espaços comerciais.",
        "servicos_titulo": "Como podemos ajudar no seu projeto.",
        "servicos_lead": "Cada projeto começa ouvindo como você usa o espaço.",
        "servicos": [("Projeto arquitetônico", "Projetos residenciais e comerciais completos."),
                     ("Interiores", "Ambientes funcionais, bonitos e com a sua cara."),
                     ("Reformas", "Planejamento da reforma para evitar surpresas na obra."),
                     ("Visualização 3D", "Veja o resultado antes de começar a obra."),
                     ("Regularização", "Apoio na documentação e na aprovação do projeto."),
                     ("Acompanhamento de obra", "Visitas para garantir que o projeto saia como planejado.")],
        "faq": [("Fazem projetos de apartamento?", "Sim. Atendemos apartamentos, casas e espaços comerciais."),
                ("Consigo ver o projeto antes da obra?", "Sim. As imagens em 3D ajudam a decidir com segurança."),
                ("Como funciona o orçamento?", "Depois de uma conversa inicial, enviamos uma proposta com etapas e valores.")],
        "sobre": "{nome} cria projetos {em_bairro} desde {ano}, sempre partindo das necessidades de quem vai usar o espaço.",
    },
    "6622300": {
        "rotulo": "Corretora de seguros", "fotos": "seguros",
        "titulos": ["Proteção certa para o que importa para você.",
                    "Seguro bem feito, com atendimento de verdade.",
                    "Compare e contrate o seguro ideal com quem entende."],
        "intro": "Cotamos com várias seguradoras para encontrar a melhor proteção para você, sua família e sua empresa.",
        "servicos_titulo": "Seguros para cada momento.",
        "servicos_lead": "A gente compara opções e explica cada detalhe antes de você decidir.",
        "servicos": [("Seguro auto", "Cobertura para o seu carro com assistência 24 horas."),
                     ("Seguro residencial", "Proteção para a casa e o que está dentro dela."),
                     ("Seguro empresarial", "Coberturas para o patrimônio e a operação da empresa."),
                     ("Seguro de vida", "Tranquilidade para quem depende de você."),
                     ("Planos de saúde", "Opções individuais, familiares e empresariais."),
                     ("Ajuda no sinistro", "Acompanhamento quando você mais precisa.")],
        "faq": [("Vocês trabalham com quais seguradoras?", "Com várias. Assim conseguimos comparar preço e cobertura para o seu caso."),
                ("A cotação tem custo?", "Não. Você recebe as opções e decide com calma."),
                ("E se eu precisar acionar o seguro?", "A gente acompanha o processo junto com você, do início ao fim.")],
        "sobre": "{nome} atende {em_bairro} desde {ano}, ajudando famílias e empresas a escolher a proteção certa.",
    },
}
ICONE_SERVICO = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
                 'stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>')


# Fotos gratuitas do Unsplash (licença Unsplash: uso comercial livre, sem custo).
# hero = foto principal (uma é sorteada por empresa); fotos = galeria.
FOTOS = {
    "restaurante": {
        "hero": ["1776763255189-3c8237aec808", "1667388969250-1c7220bf3f37", "1517248135467-4c7edcad34c4"],
        "fotos": ["1628521061262-19b5cdb7eee5", "1709114107937-6dec855d9ab5", "1653681472495-0a62d97e37fb", "1626379907504-327b925f4b79"],
    },
    "lanchonete": {
        "hero": ["1562967914-70f9865b4c2f", "1550005399-c95f859c0fc7"],
        "fotos": ["1653681472495-0a62d97e37fb", "1626379907504-327b925f4b79", "1550005399-c95f859c0fc7", "1709114107937-6dec855d9ab5"],
    },
    "bar": {
        "hero": ["1783447036642-90a65ff85a0f", "1494346480775-936a9f0d0877", "1786209677036-1580ca1b280d"],
        "fotos": ["1562967914-70f9865b4c2f", "1709114107937-6dec855d9ab5", "1628521061262-19b5cdb7eee5", "1508424757105-b6d5ad9329d0"],
    },
    "salao": {
        "hero": ["1580618672591-eb180b1a973f", "1774660810725-fb04e002003d", "1634449571010-02389ed0f9b0"],
        "fotos": ["1600948836101-f9ffda59d250", "1560869713-7d0a29430803", "1595475884562-073c30d45670", "1633681926022-84c23e8cb2d6"],
    },
    "estetica": {
        "hero": ["1570172619644-dfd03ed5d881", "1544161515-4ab6ce6db874", "1600334129128-685c5582fd35"],
        "fotos": ["1540555700478-4be289fbecef", "1600334089648-b0d9d3028eb2", "1761718209835-c8586b7dcac0", "1595475884562-073c30d45670"],
    },
    "academia": {
        "hero": ["1761839258420-5c3e2f2e2a74", "1517836357463-d25dfeac3438", "1623874514711-0f321325f318"],
        "fotos": ["1576678927484-cc907957088c", "1771586791190-97ed536c54af", "1757924284732-4189190321cf", "1534438327276-14e5300c3a48"],
    },
}
FOTOS.update({
    "sushi": {
        "hero": ["1553621042-f6e147245754", "1563612116625-3012372fccce", "1579584425555-c3ce17fd4351"],
        "fotos": ["1761314025679-1bc4e2f6f7fe", "1770164520620-a5612325635b", "1761314026068-f07ec1ce6e2b", "1579871494447-9811cf80d66c"],
    },
    "contabilidade": {
        "hero": ["1713946598391-ebf4255cdd64", "1713947503588-8ff8196dc4a3", "1664382951020-41874ae61a44"],
        "fotos": ["1683884361203-69b7f969e9ff", "1758518731706-be5d5230e5a5", "1517048676732-d65bc937f952", "1713461983836-de0a45009424"],
    },
    "consultoria": {
        "hero": ["1557804506-669a67965ba0", "1573164574572-cb89e39749b4", "1630487656049-6db93a53a7e9"],
        "fotos": ["1758518731706-be5d5230e5a5", "1517048676732-d65bc937f952", "1577415124269-fc1140a69e91", "1573167507387-6b4b98cb7c13"],
    },
    "projetos": {
        "hero": ["1503387762-592deb58ef4e", "1503387837-b154d5074bd2", "1603901622056-0a5bee231395"],
        "fotos": ["1762146828422-50a8bd416d3c", "1542621334-a254cf47733d", "1721244654392-9c912a6eb236", "1630487656049-6db93a53a7e9"],
    },
    "seguros": {
        "hero": ["1756982477661-107a1c72c8fd", "1597524678053-5e6fef52d8a3", "1648221350871-e3ae3c8d0f58"],
        "fotos": ["1758227365187-016878604d94", "1597524678053-5e6fef52d8a3", "1756982477661-107a1c72c8fd", "1577415124269-fc1140a69e91"],
    },
})
GRUPO_FOTOS = {"5611201": "restaurante", "5611203": "lanchonete", "5611204": "bar", "5611205": "bar",
               "9602501": "salao", "9602502": "estetica", "9313100": "academia"}


def foto_url(pid: str, largura: int) -> str:
    return f"https://images.unsplash.com/photo-{pid}?auto=format&fit=crop&w={largura}&q=70"


ICONE_WHATS = ('<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2zm0 18.2a8.2 8.2 0 0 1-4.2-1.2l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8-.2-.1-.4-.1-.6.1l-.8 1c-.1.2-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.2-.4.2-.4.7-1.3.1-.2 0-.3 0-.4l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.3 3 3 0 0 0-.9 2.2 5.2 5.2 0 0 0 1.1 2.7 11.8 11.8 0 0 0 4.5 4c1.7.7 2.3.8 3.2.6a2.7 2.7 0 0 0 1.8-1.3 2.2 2.2 0 0 0 .2-1.3c-.1-.1-.3-.2-.5-.3z"/></svg>')
ICONE_FONE = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/></svg>')


# Duas ou três variações de cor por ramo, escolhidas pelo CNPJ (sempre a mesma para a mesma empresa)
SOBRE_SUSHI = "{nome} serve {em_bairro} desde {ano}. Tudo é preparado na hora, para chegar na sua mesa ou na sua casa do jeito certo."

CORES = {
    "sushi": [("#D7263D", "#0E0D0C"), ("#C1121F", "#0E0D0C"), ("#E4572E", "#0E0D0C")],
    "servicos": [("#1F7A6B", "#12324A"), ("#2F6FB0", "#12324A"), ("#B5762E", "#12324A")],
    "estetica": [("#5B2333", "#B88A5A"), ("#2F3E46", "#B5838D"), ("#4A3352", "#C29B6C")],
    "restaurante": [("#B5452B", "#4D5B3A"), ("#8C2F39", "#3F5A4C"), ("#A4532A", "#2F4858")],
    "academia": [("#F97316", "#0F1115"), ("#EAB308", "#0F1115"), ("#84CC16", "#0F1115")],
}

SUFIXOS = r"\b(LTDA|ME|EPP|EIRELI|S\.?A\.?|S/A|MEI|EI|SLU|LIMITADA)\b\.?"
MINUSCULAS = {"de", "da", "do", "das", "dos", "e", "em", "a", "o", "na", "no", "com"}
SIGLAS = {"RJ", "SPA", "CT", "BBQ", "GYM"}

# A Receita guarda tudo sem acento. Correções das palavras mais comuns.
ACENTOS = {
    "americas": "Américas", "patria": "Pátria", "voluntarios": "Voluntários", "sao": "São",
    "jose": "José", "joao": "João", "conceicao": "Conceição", "uniao": "União", "praca": "Praça",
    "gavea": "Gávea", "meier": "Méier", "jacarepagua": "Jacarepaguá", "grajau": "Grajaú",
    "andarai": "Andaraí", "maracana": "Maracanã", "estacio": "Estácio", "humaita": "Humaitá",
    "botanico": "Botânico", "gloria": "Glória", "saude": "Saúde", "getulio": "Getúlio",
    "antonio": "Antônio", "inacio": "Inácio", "niteroi": "Niterói", "itanhanga": "Itanhangá",
    "forca": "Força", "estetica": "Estética", "salao": "Salão", "cafe": "Café", "pao": "Pão",
    "acai": "Açaí", "espaco": "Espaço", "japones": "Japonês", "acougue": "Açougue",
    "lavradio": "Lavradio", "republica": "República", "princesa": "Princesa", "marques": "Marquês",
    "sebastiao": "Sebastião", "vitoria": "Vitória", "lucio": "Lúcio", "nossa": "Nossa",
    "senhora": "Senhora", "pinheiro": "Pinheiro", "barao": "Barão", "visconde": "Visconde",
    "maua": "Mauá", "catete": "Catete", "fatima": "Fátima", "olimpica": "Olímpica",
    "contabil": "Contábil", "contabeis": "Contábeis", "solucoes": "Soluções", "servicos": "Serviços",
    "gestao": "Gestão", "tributaria": "Tributária", "construcao": "Construção", "japao": "Japão",
    "seguranca": "Segurança", "previdencia": "Previdência", "solida": "Sólida",
}

# Preposição certa para o bairro ("na Tijuca", "no Centro", "em Botafogo")
BAIRRO_NA = ("Barra", "Tijuca", "Lapa", "Gávea", "Urca", "Penha", "Ilha", "Praça", "Glória",
             "Taquara", "Pavuna", "Freguesia", "Saúde", "Gamboa", "Abolição", "Piedade")
BAIRRO_NO = ("Centro", "Leblon", "Flamengo", "Catete", "Méier", "Recreio", "Rio Comprido",
             "Andaraí", "Grajaú", "Leme", "Humaitá", "Jardim", "Cosme Velho", "Engenho",
             "Maracanã", "Estácio", "Rocha", "Cachambi", "Caju", "Joá", "Itanhangá", "Anil",
             "Riachuelo", "Lins", "Encantado", "Pechincha", "Galeão", "Camorim")


def em_bairro(bairro: str) -> str:
    if not bairro:
        return "no Rio"
    if bairro.startswith(BAIRRO_NA):
        return f"na {bairro}"
    if bairro.startswith(BAIRRO_NO):
        return f"no {bairro}"
    return f"em {bairro}"


# ------------------------------------------------------------------ limpeza de dados
def titulo(txt: str) -> str:
    palavras = txt.lower().split()
    saida = []
    for i, p in enumerate(palavras):
        if p in ACENTOS:
            saida.append(ACENTOS[p] if not (i > 0 and p in MINUSCULAS) else p)
        elif p.upper() in SIGLAS:
            saida.append(p.upper())
        elif i > 0 and p in MINUSCULAS:
            saida.append(p)
        else:
            saida.append(p[:1].upper() + p[1:])
    return " ".join(saida)


def nome_empresa(fantasia: str, razao: str) -> str:
    bruto = (fantasia or "").strip()
    if not re.search(r"[A-Za-zÀ-ú]{2,}", bruto):
        if re.search(r"\d{11}", razao or ""):
            return ""  # razão social com CPF = nome de pessoa; sem nome fantasia, pula
        bruto = razao or ""
    bruto = re.sub(r"\d", "", bruto)                 # razão social de MEI traz CPF
    bruto = re.sub(SUFIXOS, "", bruto, flags=re.I)
    bruto = re.sub(r"[\-–_/]+\s*$", "", bruto)
    bruto = re.sub(r"\s+", " ", bruto).strip(" -.,")
    return titulo(bruto) if bruto else ""


def nome_e_pessoa(fantasia: str, razao: str) -> bool:
    """MEI cujo nome fantasia é só o nome do dono.

    A razão social de empresário individual é o nome da pessoa com o CPF no fim
    ("MARIA DA SILVA 12345678900") ou, nas mais novas, com a raiz do CNPJ na frente
    ("16.972.024 MARIA DA SILVA").
    """
    razao = razao or ""
    if not (re.search(r"\d{11}", razao) or re.match(r"\s*\d{2}\.?\d{3}\.?\d{3}\s", razao)):
        return False
    def palavras(t: str) -> set[str]:
        t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().upper()
        return {p for p in re.findall(r"[A-Z]+", t) if len(p) > 1}
    f, r = palavras(fantasia), palavras(razao)
    return not f or (len(f) >= 2 and f <= r)


def slugify(txt: str) -> str:
    t = unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:50]


def telefone(fone: str) -> tuple[str, str, str]:
    """Retorna (texto formatado, href, rótulo do botão)."""
    d = re.sub(r"\D", "", fone or "")
    if len(d) == 11 and d[2] == "9":
        fmt = f"({d[:2]}) {d[2:7]}-{d[7:]}"
        return fmt, f"https://wa.me/55{d}", "Chamar no WhatsApp"
    if len(d) == 10:
        fmt = f"({d[:2]}) {d[2:6]}-{d[6:]}"
        return fmt, f"tel:+55{d}", "Ligar agora"
    return "", "", ""


def escolha(lista, chave: str, sal: str = ""):
    h = int(hashlib.md5((chave + sal).encode()).hexdigest(), 16)
    return lista[h % len(lista)]


# ------------------------------------------------------------------ render
def render(tpl: str, dados: dict) -> str:
    def troca(m):
        k = m.group(1)
        v = dados.get(k, "")
        return str(v) if k.endswith("_html") or k.endswith("_url") else html.escape(str(v))
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", troca, tpl)


def barra_previa(nome: str, slug: str) -> str:
    msg = quote(f"Oi, Hugo! Vi a prévia do site de {nome} ({config.BASE_URL}{slug}) e quero conversar.")
    if config.HUGO_WHATSAPP:
        href = f"https://wa.me/{config.HUGO_WHATSAPP}?text={msg}"
    else:
        href = f"mailto:{config.REMETENTE_EMAIL}?subject={quote('Site: ' + nome)}"
    return (
        '<div class="previa" role="note">'
        f'<p>Esta é uma prévia que o Hugo, da saffier.cc, montou para {html.escape(nome)}. '
        'Textos e fotos são ilustrativos e tudo pode ser ajustado.</p>'
        f'<a href="{html.escape(href)}">Quero este site</a>'
        '</div>'
    )


def ramo_efetivo(cnae: str, nome: str, ramo_sql: str) -> str:
    """Template a usar: sushi pelo nome, serviços pelo CNAE, senão o ramo da consulta."""
    if cnae in PROFISSOES:
        return "servicos"
    if cnae in SERVICOS:
        if ramo_sql == "restaurante" and SUSHI_RE.search(nome):
            return "sushi"
        return ramo_sql if ramo_sql in ("estetica", "restaurante", "academia") else ""
    return ""


def montar(lead: dict, slug: str) -> dict | None:
    cnae = (lead.get("cnae_principal") or "").strip()
    nome = nome_empresa(lead.get("nome_fantasia", ""), lead.get("razao_social", ""))
    if not nome:
        return None
    ramo = ramo_efetivo(cnae, nome, lead.get("ramo") or "")
    if not ramo:
        return None
    cnpj = lead.get("cnpj", "")
    bairro = titulo(lead.get("bairro") or "") or ""
    ano = (lead.get("data_abertura") or "")[:4] or "muitos anos"
    bairro_txt = bairro or "o Rio"
    fone_fmt, fone_href, fone_rotulo = telefone(lead.get("telefone_1") or lead.get("telefone_2") or "")
    endereco = ", ".join(x for x in [titulo(lead.get("logradouro") or ""), lead.get("numero") or ""] if x)
    end_completo = ", ".join(x for x in [endereco, bairro, "Rio de Janeiro - RJ"] if x)
    cor_a, cor_b = escolha(CORES[ramo], cnpj)

    prof = PROFISSOES.get(cnae) if ramo == "servicos" else None
    if prof:
        servicos_html = "\n".join(
            f'<li><span class="ico">{ICONE_SERVICO}</span><h3>{html.escape(n)}</h3><p>{html.escape(d)}</p></li>'
            for n, d in prof["servicos"])
        faq_html = "\n".join(f"<details><summary>{html.escape(q)}</summary><p>{html.escape(r)}</p></details>"
                             for q, r in prof["faq"])
    else:
        lista = SERVICOS_SUSHI if ramo == "sushi" else SERVICOS[cnae]
        servicos_html = "\n".join(f"<li>{html.escape(s)}</li>" for s in lista)
        faq_html = ""
    if fone_href:
        icone = ICONE_WHATS if "wa.me" in fone_href else ICONE_FONE
        href = fone_href
        rotulo = "Pedir pelo WhatsApp" if (ramo == "sushi" and "wa.me" in fone_href) else fone_rotulo
    else:
        icone, href, rotulo = "", f"mailto:{lead.get('email','')}", "Mandar um e-mail"
    cta_html = f'<a class="btn btn-cheio" href="{html.escape(href)}">{icone}{rotulo}</a>'
    flutua_html = (f'<a class="flutua" href="{html.escape(href)}" aria-label="{rotulo}">{icone}</a>'
                   if fone_href else "")

    grupo = FOTOS[prof["fotos"] if prof else ("sushi" if ramo == "sushi" else GRUPO_FOTOS[cnae])]
    hero = escolha(grupo["hero"], cnpj, "h")
    giro = int(hashlib.md5((cnpj + "g").encode()).hexdigest(), 16) % len(grupo["fotos"])
    fotos = grupo["fotos"][giro:] + grupo["fotos"][:giro]

    return {
        "nome": nome,
        "titulo": escolha(prof["titulos"] if prof else TITULOS[ramo], cnpj, "t").format(em_bairro=em_bairro(bairro), ano=ano),
        "intro": prof["intro"] if prof else (INTRO_SUSHI if ramo == "sushi" else INTRO[ramo]),
        "sobre": (prof["sobre"] if prof else (SOBRE_SUSHI if ramo == "sushi" else SOBRE[ramo])).format(
            nome=nome, em_bairro=em_bairro(bairro), ano=ano),
        "rotulo": prof["rotulo"] if prof else "",
        "servicos_titulo": prof["servicos_titulo"] if prof else "",
        "servicos_lead": prof["servicos_lead"] if prof else "",
        "faq_html": faq_html,
        "bairro": bairro_txt,
        "ano": ano,
        "endereco": end_completo,
        "telefone": fone_fmt or (lead.get("email") or ""),
        "mapa_url": "https://www.google.com/maps?output=embed&q=" + quote(end_completo),
        "rota_url": "https://www.google.com/maps/dir/?api=1&destination=" + quote(end_completo),
        "em_bairro": em_bairro(bairro),
        "foto_hero_url": foto_url(hero, 2000),
        "foto_1_url": foto_url(fotos[0], 1200),
        "foto_2_url": foto_url(fotos[1], 900),
        "foto_3_url": foto_url(fotos[2], 900),
        "foto_lateral_url": foto_url(fotos[3], 1100),
        "flutua_html": flutua_html,
        "servicos_html": servicos_html,
        "cta_html": cta_html,
        "previa_html": barra_previa(nome, slug),
        "cor_a": cor_a,
        "cor_b": cor_b,
        "ramo": ramo,
        # contabilidade tem modelo próprio (p/templates/contabilidade.html); o ramo continua "servicos" nas métricas
        "template": "contabilidade" if cnae in ("6920601", "6920602") else ramo,
    }


# ------------------------------------------------------------------ Supabase
def _chave() -> str:
    k = os.getenv("SAFFIER_SUPABASE_SECRET") or getpass.getpass("Chave secreta do Supabase (sb_secret_...): ")
    return k.strip()


def supabase(metodo: str, caminho: str, chave: str, corpo=None, prefer: str = ""):
    url = config.SUPABASE_URL.rstrip("/") + "/rest/v1/" + caminho
    cab = {"apikey": chave, "Content-Type": "application/json", "Accept": "application/json"}
    if chave.startswith("eyJ"):  # chave antiga (JWT service_role)
        cab["Authorization"] = f"Bearer {chave}"
    if prefer:
        cab["Prefer"] = prefer
    dados = json.dumps(corpo).encode() if corpo is not None else None
    req = urllib.request.Request(url, data=dados, method=metodo, headers=cab)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            txt = r.read().decode()
            return json.loads(txt) if txt else None
    except urllib.error.HTTPError as e:
        sys.exit(f"Erro do Supabase ({e.code}): {e.read().decode()[:500]}")


def slugs_ocupados(bases: list[str], chave: str) -> dict[str, str]:
    """slug -> cnpj de quem já está no banco, para não sobrescrever outra empresa."""
    ocupados: dict[str, str] = {}
    for i in range(0, len(bases), 40):
        filtro = ",".join(f"slug.like.{b}*" for b in bases[i:i + 40])
        for linha in supabase("GET", f"previas?select=slug,cnpj&or=({quote(filtro, safe=',.*()')})", chave) or []:
            ocupados[linha["slug"]] = linha.get("cnpj") or ""
    return ocupados


# ------------------------------------------------------------------ principal
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--limite", type=int, default=0)
    modo = ap.add_mutually_exclusive_group(required=True)
    modo.add_argument("--publicar", action="store_true", help="grava no Supabase e monta a fila de envio")
    modo.add_argument("--conferir", action="store_true", help="só gera HTML local em saida/conferir/")
    a = ap.parse_args()

    # 1. Lê os leads e monta os dados de cada prévia
    leads = []
    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        for lead in csv.DictReader(f):
            nome = nome_empresa(lead.get("nome_fantasia", ""), lead.get("razao_social", ""))
            if not nome or not ramo_efetivo((lead.get("cnae_principal") or "").strip(), nome, lead.get("ramo") or ""):
                continue
            base = slugify(f"{nome} {lead.get('bairro') or ''}") or slugify(nome)
            leads.append((lead, nome, base))
            if a.limite and len(leads) >= a.limite:
                break

    chave = _chave() if a.publicar else ""
    ocupados = slugs_ocupados(sorted({b for _, _, b in leads}), chave) if a.publicar else {}

    usados: set[str] = set()
    linhas, fila = [], []
    agora = datetime.now(timezone.utc).isoformat()
    for lead, nome, base in leads:
        cnpj = lead.get("cnpj", "")
        slug, n = base, 2
        # mesmo slug de OUTRA empresa (no banco ou nesta rodada) -> acrescenta número
        while slug in usados or (slug in ocupados and ocupados[slug] != cnpj):
            slug, n = f"{base}-{n}", n + 1
        dados = montar(lead, slug)
        if not dados:
            continue
        usados.add(slug)
        ramo = dados.pop("ramo")
        modelo = dados.pop("template", ramo)
        linhas.append({"slug": slug, "template": modelo, "dados": dados, "cnpj": cnpj,
                       "nome": nome, "ativo": True, "atualizado_em": agora})
        fila.append({
            "cnpj": cnpj, "email": (lead.get("email") or "").strip().lower(),
            "nome": nome, "ramo": ramo, "bairro": dados["bairro"],
            "email_gratuito": lead.get("email_gratuito", ""),
            "email_dominio": lead.get("email_dominio", ""),
            "mei": lead.get("mei", ""),
            "nome_pessoa": "t" if nome_e_pessoa(lead.get("nome_fantasia", ""), lead.get("razao_social", "")) else "f",
            "url": f"{config.BASE_URL}{slug}",
        })

    SAIDA.mkdir(exist_ok=True)

    # 2a. Conferir: HTML local, sem publicar
    if a.conferir:
        destino = SAIDA / "conferir"
        destino.mkdir(exist_ok=True)
        for linha in linhas:
            tpl = (TEMPLATES / f"{linha['template']}.html").read_text(encoding="utf-8")
            (destino / f"{linha['slug']}.html").write_text(render(tpl, linha["dados"]), encoding="utf-8")
        print(f"{len(linhas)} prévias para conferir em {destino} (nada foi publicado)")
        return

    # 2b. Publicar: grava no Supabase (atualiza se o slug já for da mesma empresa)
    for i in range(0, len(linhas), 200):
        supabase("POST", "previas?on_conflict=slug", chave, linhas[i:i + 200],
                 prefer="resolution=merge-duplicates,return=minimal")

    with open(SAIDA / "fila_envio.csv", "w", newline="", encoding="utf-8") as f:
        campos = ["cnpj", "email", "nome", "ramo", "bairro", "email_gratuito", "email_dominio", "mei", "nome_pessoa", "url"]
        w = csv.DictWriter(f, fieldnames=campos)
        w.writeheader()
        w.writerows(fila)

    print(f"{len(linhas)} prévias publicadas em {config.BASE_URL}<slug>")
    print(f"Fila de envio: {SAIDA / 'fila_envio.csv'}")


if __name__ == "__main__":
    sys.exit(main())
