"""Gera o guia em PDF com diagramas de controles ou capturas da própria interface."""
import argparse
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader,simpleSplit
from reportlab.pdfgen import canvas

PAGES=[
("Primeira abertura","Abra a demonstração",[
 ("Extraia a pasta inteira","No Explorador do Windows, clique com o botão direito no ZIP e escolha Extrair tudo. Abra a nova pasta."),
 ("Abra AeroTrace.exe","O programa vem acompanhado das bibliotecas de que precisa. Mantenha os arquivos juntos."),
 ("Clique em Demonstração","Escolha uma pasta onde possa salvar Demonstracao.at3. Você verá cinco fontes com 90 registros sintéticos.")],
 ["AeroTrace.exe","Demonstração","Salvar projeto"],"Depois, use Projetos e Abrir para retomar o trabalho."),
("Importação","Traga uma cópia dos seus arquivos",[
 ("Crie um projeto","Em Projetos, escolha Novo projeto. Salve o arquivo .at3 em uma pasta local."),
 ("Confira as colunas e o fuso","Para CSV, use Prévia e campos CSV. Confira longitude/X, latitude/Y e o horário. Informe o fuso somente quando ele estiver documentado."),
 ("Selecione as fontes","Em Importação de dados, clique em Selecionar arquivos. Para SHP, mantenha os componentes na mesma pasta. A barra mostra a etapa e a quantidade processada.")],
 ["Novo projeto","Prévia e campos CSV","Selecionar arquivos"],"Cada fonte concluída fica salva. Cancelar desfaz a fonte em andamento."),
("Leitura dos registros","Confira o que o GPS registrou",[
 ("Abra Registros GPS","Navegue pelas páginas e dê dois cliques em uma linha. Compare o horário original com o UTC e examine os atributos."),
 ("Encontre o ponto no mapa","Na inspeção, use Ver registro no mapa. Arraste a área do mapa e use + ou −. O texto informa quantas posições os símbolos representam."),
 ("Examine a cobertura","Em Linha do tempo, escolha o período. Em Qualidade dos dados, veja horários ausentes, duplicações e lacunas.")],
 ["Registros GPS","Inspecionar","Ver registro no mapa"],"O início e o fim de uma gravação indicam os limites do arquivo. Um intervalo sem dados permanece desconhecido."),
("Saída e conferência","Leve o resultado para o ArcGIS",[
 ("Confira o filtro","Em Exportações, escolha a fonte, o período ou o ID desejado. Sem filtro, a exportação inclui todos os registros do projeto."),
 ("Salve o GeoPackage","Clique em GPKG. No ArcGIS Pro, use Adicionar Dados, abra o .gpkg e selecione a camada registros. A geometria usa WGS84."),
 ("Guarde o relatório","Em Relatórios, gere um PDF. Para revisão independente, exporte também o ZIP auditável. Feche o AeroTrace antes de copiar o projeto para backup.")],
 ["Exportações","GPKG","Camada registros"],"A redução de símbolos na tela se aplica ao mapa. A exportação percorre toda a seleção."),
("Laboratório sintético","Revise uma interpretação",[
 ("Escolha um cenário","Abra Pesquisa de trajetórias ou Pesquisa de imobilidade. Alterne entre amostragem regular e com ruído."),
 ("Compare os segmentos","Observe os IDs inicial e final, duração e distância calculada. Dê dois cliques para ver as amostras do segmento."),
 ("Anote sua revisão","Selecione a linha e clique em Revisar seleção. Registre sua hipótese e justificativa. Exportar revisados grava os segmentos e suas amostras em GeoJSON ou JSONL.")],
 ["Cenário sintético","Revisar seleção","Exportar revisados"],"O ruído pode produzir distância acumulada mesmo em um cenário de posição constante.")]
def draw(path,images=None):
    doc=canvas.Canvas(str(path),pagesize=A4);width,height=A4
    doc.setTitle("AeroTrace 3.0 · Guia ilustrado")
    def wrap(txt,x,y,w,font="Helvetica",size=12,leading=16):
        doc.setFont(font,size)
        for line in simpleSplit(txt,font,size,w):
            doc.drawString(x,y,line);y-=leading
        return y
    for i,(tag,title,items,controls,foot) in enumerate(PAGES,1):
        doc.setFillColor(colors.HexColor("#153c43"));doc.rect(0,height-145,width,145,stroke=0,fill=1)
        doc.setFillColor(colors.HexColor("#aaded0"));doc.setFont("Helvetica-Bold",11);doc.drawString(40,height-44,"AEROTRACE   /   GUIA ILUSTRADO   /   3.0")
        doc.setFillColor(colors.white);doc.setFont("Helvetica-Bold",27);doc.drawString(40,height-93,title)
        doc.setFont("Helvetica",13);doc.drawString(40,height-121,tag)
        y=height-176
        for n,(h,d) in enumerate(items,1):
            doc.setFillColor(colors.HexColor("#12685e"));doc.circle(53,y-1,12,stroke=0,fill=1);doc.setFillColor(colors.white)
            doc.setFont("Helvetica-Bold",11);doc.drawCentredString(53,y-5,str(n))
            doc.setFillColor(colors.HexColor("#153c43"));doc.setFont("Helvetica-Bold",15);doc.drawString(76,y-5,h)
            y=wrap(d,76,y-26,width-119,size=12)-18
        picture=Path(images)/f"{i}.png" if images else None
        if picture and picture.is_file():
            img=ImageReader(str(picture));a,b=img.getSize();scale=min((width-80)/a,305/b)
            doc.drawImage(img,(width-a*scale)/2,128,width=a*scale,height=b*scale,mask="auto")
            doc.setFont("Helvetica",9);doc.drawString(40,114,"Tela da versão 3.0 com o projeto de demonstração.")
        else:
            doc.setFont("Helvetica-Bold",12);doc.drawString(40,272,"Caminho na interface")
            for j,label in enumerate(controls):
                x=40+j*173
                doc.setFillColor(colors.HexColor("#e4efea"));doc.roundRect(x,187,154,58,8,stroke=0,fill=1)
                doc.setFillColor(colors.HexColor("#184e51"));wrap(label,x+10,211,138,"Helvetica-Bold",11)
                if j<2:doc.drawString(x+158,211,">")
        doc.setFillColor(colors.HexColor("#154e51"));wrap(foot,40,82,width-80,"Helvetica-Bold",11,15)
        doc.setFont("Helvetica",9);doc.drawString(40,32,"AeroTrace 3.0.0   |   Manual do usuário");doc.drawRightString(width-40,32,f"{i} / {len(PAGES)}")
        doc.showPage()
    doc.save()
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("saida",type=Path);p.add_argument("--imagens",type=Path)
    a=p.parse_args();draw(a.saida,a.imagens)
