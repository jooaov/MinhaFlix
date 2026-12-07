"""Títulos em português e inglês para as sagas do catálogo."""
import re

import catalogo_grupos


DEFINICOES = {
    'senhor-dos-aneis': ('O Senhor dos Anéis e O Hobbit', (
        r'(?:o )?senhor dos aneis', r'(?:the )?lord of the rings', r'(?:o |the )?hobbit',
    )),
    'mcu': ('Marvel (MCU)', (
        r'(?:os )?vingadores', r'(?:the )?avengers', r'iron man', r'homem de ferro',
        r'thor', r'captain america', r'capitao america', r'guardians of the galaxy',
        r'guardioes da galaxia', r'ant man', r'homem formiga', r'doctor strange', r'doutor estranho',
        r'black panther', r'pantera negra', r'captain marvel', r'capita marvel',
        r'black widow', r'viuva negra', r'(?:the |o )?incredible hulk', r'o incrivel hulk',
        r'shang chi', r'eternals', r'eternos$', r'(?:as )?marvels$',
        r'(?:spider man|homem aranha) (?:homecoming|far from home|no way home|de volta ao lar|longe de casa|sem volta para casa)',
        r'deadpool (?:e|and) wolverine', r'thunderbolts',
        r'(?:the )?(?:fantastic four first steps|quarteto fantastico primeiros passos)',
    )),
    'dc': ('Filmes DC', (
        r'(?:the )?batman', r'(?:the )?dark knight', r'(?:o )?cavaleiro das trevas',
        r'superman', r'man of steel', r'o homem de aco', r'wonder woman', r'mulher maravilha',
        r'aquaman', r'shazam', r'black adam', r'adao negro', r'(?:the )?flash$', r'green lantern', r'lanterna verde',
        r'(?:zack snyder s )?justice league', r'liga da justica',
        r'(?:the )?suicide squad', r'(?:o )?esquadrao suicida', r'birds of prey', r'aves de rapina',
        r'blue beetle', r'besouro azul', r'joker(?: folie a deux)?$', r'coringa(?: delirio a dois)?$',
    )),
    'harry-potter': ('Harry Potter e Animais Fantásticos', (r'harry potter', r'animais fantasticos', r'fantastic beasts')),
    'jogos-vorazes': ('Jogos Vorazes', (r'(?:the )?hunger games', r'jogos vorazes')),
    'star-wars': ('Star Wars', (r'star wars', r'guerra nas estrelas', r'rogue one', r'han solo uma historia star wars')),
    'jurassic': ('Jurassic Park e Jurassic World', (r'jurassic (?:park|world)', r'o parque dos dinossauros', r'o mundo perdido jurassic park')),
    'velozes-furiosos': ('Velozes e Furiosos', (r'velozes e furiosos', r'(?:the )?fast (?:and )?furious', r'(?:2 fast 2 furious|fast five|fast x|furious [67])$')),
    'missao-impossivel': ('Missão Impossível', (r'missao impossivel', r'mission impossible')),
    'piratas-do-caribe': ('Piratas do Caribe', (r'piratas do caribe', r'pirates of the caribbean')),
    'matrix': ('Matrix', (r'(?:the )?matrix(?: reloaded| revolutions| resurrections| ressurreicoes)?$', r'(?:the )?animatrix$')),
    'john-wick': ('John Wick', (r'john wick', r'ballerina do universo de john wick')),
    'toy-story': ('Toy Story', (r'toy story', r'lightyear$')),
    'shrek': ('Shrek e Gato de Botas', (r'shrek', r'(?:o )?gato de botas', r'puss in boots')),
    'crepusculo': ('Crepúsculo', (r'crepusculo$', r'a saga crepusculo', r'the twilight saga', r'twilight$')),
    'planeta-dos-macacos': ('Planeta dos Macacos', (r'(?:o )?planeta dos macacos', r'(?:(?:beneath|escape from|conquest of|battle for|rise of|dawn of|war for|kingdom of) the )?planet of the apes')),
}

PADROES = {id_: re.compile(r'^(?:' + '|'.join(regras) + r')(?: |$)')
           for id_, (_, regras) in DEFINICOES.items()}

# Pôster do filme escolhido para representar cada saga no catálogo.
CAPAS = {
    'senhor-dos-aneis': 'tlvsNCwWEIgwAM23aNzTmMIcPEZ.jpg',
    'mcu': 'PtSapjHdDjlVcsqdEo0u7rDE6i.jpg',
    'dc': 'dutnVGV9ljCZh84bkTE1TVZ4s4Y.jpg',
    'harry-potter': '4rtsbE9aQ1qw4gv7yYwaNYfWFoS.jpg',
    'jogos-vorazes': 'l6jn53LMu07uPt8A42JWIKi1Beb.jpg',
    'star-wars': 'dw7X9YPjjAfIxKHW04V64Bb9TB0.jpg',
    'jurassic': 'mgjJ7FH4V3exsmoHwXrmsUhn0h1.jpg',
    'velozes-furiosos': 'rKaaYM4CtuJZFdOA0SZWbaMNHbn.jpg',
    'missao-impossivel': 'zFn3CGFt0wIZPOcm2uYkZuQAi9A.jpg',
    'piratas-do-caribe': 'qlwCuP4QC79QV5pjOI08Z7KAYxP.jpg',
    'matrix': 'lDqMDI3xpbB9UQRyeXfei0MXhqb.jpg',
    'john-wick': 'lBcQGk1ygGM2wYmpypFrPp0YohN.jpg',
    'toy-story': '686F0CEPmI4ZXjFbWtIHQOBwnfI.jpg',
    'shrek': 'wxeqfC221YMptRRdzxlijAh7q8l.jpg',
    'crepusculo': 'o4ki1gYHkP6IWNdwjHvI9vzfpuC.jpg',
    'planeta-dos-macacos': 'qxe4ONZAgtC0mfsIuOyqVU9JREj.jpg',
}


def lista():
    return [{'id': id_, 'nome': nome, 'imagem': 'https://image.tmdb.org/t/p/w342/' + CAPAS[id_]}
            for id_, (nome, _) in DEFINICOES.items()]


def corresponde(grupo, saga, cache):
    if not saga:
        return True
    padrao = PADROES.get(saga)
    if padrao is None:
        return False
    tipos = {catalogo_grupos.tipo(item) for item in grupo}
    if 'tv' in tipos and 'movie' not in tipos:
        return False
    for item in grupo:
        info = cache.get(item.get('pagina'), {})
        for titulo in (item.get('nome'), info.get('titulo'), info.get('titulo_original')):
            if titulo and padrao.match(catalogo_grupos.normal(catalogo_grupos.nome_base(titulo))):
                return True
    return False
