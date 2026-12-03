from django.db import migrations

TITULO = "Rotina diária do líder de setor"
DESCRICAO = "Atividades diárias de rotina do líder de setor: agenda, reunião diária, equipe, indicadores, inspeção, processos e pendências."
ITENS = [
    ("Agenda do setor", "Verificar agenda de reuniões internas e externas"),
    ("Agenda do setor", "Verificar e responder e-mails"),
    ("Reunião diária", "Máximo de 5 minutos"),
    ("Reunião diária", "1 minuto de segurança"),
    ("Reunião diária", "Indicadores do dia anterior e acumulado do mês"),
    ("Reunião diária", "Top 3 motivos de quebras e retorno"),
    ("Reunião diária", "Objetivo principal: conscientizar e motivar a equipe"),
    ("Equipe", "Observar atestados e faltas; organizar a equipe para desenvolver o trabalho e negociar com outros setores a vinda ou o envio de colaboradores para suprir necessidades"),
    ("Equipe", "Definir horários de intervalo de descanso e refeições, priorizando intercalar colaboradores do mesmo setor"),
    ("Indicadores do dia anterior", "Service"),
    ("Indicadores do dia anterior", "Entradas/Produzido"),
    ("Indicadores do dia anterior", "Quebras"),
    ("Indicadores do dia anterior", "Retrabalho"),
    ("Indicadores do dia anterior", "Retornos"),
    ("Indicadores do dia anterior", "Decide"),
    ("Indicadores do dia anterior", "Consumo dos principais insumos (Pads, Líquido Polidor, Diamantes e Alloy)"),
    ("Indicadores do dia anterior", "Garantir o preenchimento do quadro de indicadores"),
    ("Inspeção no setor", "Observar as condições do local (temperatura, limpeza do ambiente, limpeza e funcionamento dos equipamentos e ferramentas)"),
    ("Inspeção no setor", "Observar o uso de EPI e uniformes"),
    ("Inspeção no setor", "Verificar o status dos equipamentos (quebra, mau funcionamento) e, se necessário, acionar a manutenção"),
    ("Processos", "Conhecer, fiscalizar e garantir a execução dos processos implantados"),
    ("Processos", "Fiscalizar e dar suporte à execução dos PCPs"),
    ("Processos", "Verificar o preenchimento dos registros e controles"),
    ("Gerais", "Verificar pendências (não conformidade, retrabalho e reprocesso), não deixando acumular"),
    ("Gerais", "Verificar no mapa de produção os serviços mais atrasados e designar colaborador para procurar e resolver"),
]


def semear(apps, schema_editor):
    Modelo = apps.get_model("agenda", "ModeloChecklist")
    Item = apps.get_model("agenda", "ModeloChecklistItem")
    if Modelo.objects.filter(titulo=TITULO).exists():
        return
    m = Modelo.objects.create(titulo=TITULO, descricao=DESCRICAO, ordem=1)
    Item.objects.bulk_create([Item(modelo=m, grupo=g, texto=t, ordem=i) for i, (g, t) in enumerate(ITENS, 1)])


def desfazer(apps, schema_editor):
    apps.get_model("agenda", "ModeloChecklist").objects.filter(titulo=TITULO).delete()


class Migration(migrations.Migration):

    dependencies = [("agenda", "0013_modelo_checklist")]

    operations = [migrations.RunPython(semear, desfazer)]
