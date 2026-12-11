# Configurações da prospecção de sites. Edite antes de usar.

# Endereço público das prévias (com barra no final). Servido por p/index.php.
BASE_URL = "https://saffier.cc/p/"

# Projeto do Supabase onde ficam as prévias. A chave secreta NÃO fica aqui:
# use a variável de ambiente SAFFIER_SUPABASE_SECRET (ou o script pergunta).
import os
SUPABASE_URL = os.getenv("SAFFIER_SUPABASE_URL", "https://mawpsqsvgxtfmrfspkww.supabase.co")

# Seu e-mail na Hostinger (remetente). A senha NÃO fica aqui: o enviar.py pergunta
# na hora, ou lê a variável de ambiente SAFFIER_SMTP_SENHA.
REMETENTE_EMAIL = "hugo@saffier.cc"
REMETENTE_NOME = "Hugo Saffier"

# Seu WhatsApp com DDI e DDD, só números (ex.: "5521999998888"). Usado no botão
# "Quero este site" das prévias e na assinatura. Deixe "" para usar e-mail.
HUGO_WHATSAPP = "5521988950800"
HUGO_TELEFONE_ASSINATURA = "(21) 98895-0800"

# Servidores da Hostinger
SMTP_HOST = "smtp.hostinger.com"
SMTP_PORTA = 465
IMAP_HOST = "imap.hostinger.com"
IMAP_PORTA = 993

# Ritmo de envio (piloto). Comece baixo e aumente aos poucos.
LIMITE_POR_DIA = 40
PAUSA_MIN_SEG = 60
PAUSA_MAX_SEG = 180
