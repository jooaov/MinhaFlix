from pathlib import Path
import zipfile
pasta=Path(__file__).resolve().parent
root=pasta/'roku_app'
key=(pasta/'chave_catalogo.txt').read_text(encoding='utf8').strip()
if not key or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in key): raise ValueError('Chave inválida')
config='function serverBase() as string\n return "http://192.168.0.8:8765"\nend function\nfunction serverToken() as string\n return "'+key+'"\nend function\n'
(root/'components'/'config.brs').write_text(config,encoding='utf8')
out=pasta/'catalogo_roku.zip'
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
 for name in ['manifest','source/main.brs','components/RequestTask.xml','components/RequestTask.brs','components/CatalogScene.xml','components/FrostDetailPanel.xml','LICENSE-Moonfin.txt','components/CatalogScene.brs','components/config.brs','images/placeholder.png','images/tmdb.png','images/draquina.jpg','images/icon_hd.jpg','images/icon_focus.jpg']:
  z.write(root/name,name)
 z.write(root/'data'/'friends-creditos.json','data/friends-creditos.json')
 for asset in sorted((root/'images'/'frost').glob('*')):
  z.write(asset,asset.relative_to(root).as_posix())
print('Pacote criado:',out)
