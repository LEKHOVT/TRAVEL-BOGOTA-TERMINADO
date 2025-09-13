from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from datetime import datetime
import json
import sqlite3
from contextlib import asynccontextmanager
import logging
import math
import hashlib

# Configurar logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# -------------------------
# MODELOS DE DATOS
# -------------------------
class Ubicacion(BaseModel):
    id: int
    nombre: str
    direccion: Optional[str]
    localidad: Optional[str]
    categoria: Optional[str]
    tipo: Optional[str]  # urbano/natural
    gastronomia: Optional[List[str]] = None
    servicios: Optional[List[str]] = None
    latitud: Optional[float]
    longitud: Optional[float]
    descripcion: Optional[str] = None
    precio_aprox: Optional[float] = None
    rating: Optional[float] = None

class ConsultaUsuario(BaseModel):
    usuario_id: str
    ubicacion_id: int
    timestamp: datetime
    tipo_consulta: str  # busqueda, click, favorito

class FiltroBusqueda(BaseModel):
    localidad: Optional[str] = None
    categoria: Optional[str] = None
    tipo: Optional[str] = None
    gastronomia: Optional[str] = None
    servicio: Optional[str] = None

# -------------------------
# UTILS
# -------------------------
def deterministic_price_and_rating(seed_text: str, categoria: str):
    # Deterministic pseudo-random values based on seed_text so repeated calls son iguales
    h = int(hashlib.sha256(seed_text.encode('utf-8')).hexdigest()[:8], 16)
    # price by category baseline
    base = {
        "gastronomía": 40000,
        "entretenimiento": 30000,
        "cultura": 15000,
        "naturaleza": 20000,
        "recreación": 20000,
        "religión": 5000,
        "educación": 10000,
    }.get(categoria, 20000)
    # add some deterministic variance
    price = base + (h % (base // 2 + 1))
    # rating 2.5 - 5.0
    rating = 2.5 + ((h % 2500) / 1000.0)
    if rating > 5.0:
        rating = 5.0
    # round
    return round(price, 0), round(rating, 1)

def calcular_distancia(lat1, lon1, lat2, lon2):
    R = 6371  # radio de la Tierra en km
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat/2) ** 2 +
         math.cos(math.radians(lat1)) *
         math.cos(math.radians(lat2)) *
         math.sin(dlon/2) ** 2)
    return 2 * R * math.asin(math.sqrt(a))

# -------------------------
# LISTA DE UBICACIONES BASE (ahora incluye precio_aprox, rating)
# -------------------------
ubicaciones_base = [
    (1, "Museo del Oro", "Cra. 6 #15-88", "La Candelaria", "cultura", "urbano",
     json.dumps(["cafetería", "tienda"]), json.dumps(["guía", "audioguía"]),
     4.6018, -74.0715,
     "Museo con la colección de orfebrería prehispánica más grande del mundo",
     None, None),

    (2, "Cerro de Monserrate", "Cra. 2 Este #21-48", "Santa Fe", "religión", "natural",
     json.dumps([]), json.dumps(["funicular", "teleférico", "restaurantes"]),
     4.6056, -74.0565,
     "Santuario icónico de Bogotá con vistas panorámicas de la ciudad",
     None, None),

    (3, "Centro Histórico de La Candelaria", None, "La Candelaria", "cultura", "urbano",
     json.dumps([]), json.dumps(["recorridos guiados"]),
     4.5964, -74.0721,
     "Barrio histórico con arquitectura colonial, museos y teatros",
     None, None),

    (4, "Plaza de Bolívar", None, "La Candelaria", "cultura", "urbano",
     json.dumps([]), json.dumps(["espacio público"]),
     4.5981, -74.0760,
     "Plaza principal de Bogotá rodeada por edificios históricos",
     None, None),

    (5, "Plaza del Chorro de Quevedo", None, "La Candelaria", "cultura", "urbano",
     json.dumps(["bares", "cafeterías"]), json.dumps(["espacio cultural"]),
     4.5965, -74.0697,
     "Plaza pequeña considerada el lugar de fundación de Bogotá",
     None, None),

    (6, "Parque Simón Bolívar", None, "Teusaquillo", "recreación", "urbano",
     json.dumps([]), json.dumps(["conciertos", "lagos", "zonas verdes"]),
     4.6589, -74.0930,
     "Parque urbano más grande de Bogotá, escenario de eventos masivos",
     None, None),

    (7, "Jardín Botánico de Bogotá", "Av. Calle 63 #68-95", "Engativá", "naturaleza", "urbano",
     json.dumps(["cafetería"]), json.dumps(["invernaderos", "talleres"]),
     4.6656, -74.0944,
     "Espacio dedicado a la conservación de flora andina y amazónica",
     None, None),

    (8, "Museo de Botero", "Calle 11 #4-41", "La Candelaria", "cultura", "urbano",
     json.dumps([]), json.dumps(["entrada gratuita", "guía"]),
     4.5982, -74.0721,
     "Museo con obras de Fernando Botero y otros artistas internacionales",
     None, None),

    (9, "Teatro Colón", "Calle 10 #5-32", "La Candelaria", "cultura", "urbano",
     json.dumps([]), json.dumps(["funciones teatrales", "ópera"]),
     4.5987, -74.0730,
     "Principal teatro histórico de la ciudad",
     None, None),

    (10, "Plaza Fundacional de Usaquén", None, "Usaquén", "cultura", "urbano",
     json.dumps(["mercado gastronómico"]), json.dumps(["ferias artesanales"]),
     4.6930, -74.0308,
     "Plaza colonial famosa por su mercado de pulgas y restaurantes",
     None, None),

    (11, "Museo Nacional de Colombia", "Cra. 7 #28-66", "La Candelaria", "cultura", "urbano",
     json.dumps([]), json.dumps(["exposiciones permanentes", "exposiciones temporales"]),
     4.6156, -74.0660,
     "El museo más antiguo de Colombia con una vasta colección de arte y objetos históricos",
     None, None),

    (12, "Museo de los Niños", "Cra. 60 #63-27", "Teusaquillo", "educación", "urbano",
     json.dumps(["cafetería"]), json.dumps(["exposiciones interactivas", "talleres"]),
     4.6580, -74.0949,
     "Museo interactivo con exposiciones científicas y educativas para niños y familias",
     None, None),

    (13, "MAMBO", "Cra. 7 #24-89", "La Candelaria", "cultura", "urbano",
     json.dumps([]), json.dumps(["arte contemporáneo", "exposiciones temporales"]),
     4.6097, -74.0725,
     "Museo dedicado al arte moderno y contemporáneo colombiano e internacional",
     None, None),

    (14, "Cinemanía", "Cra. 15 #87-45", "Chicó", "entretenimiento", "urbano",
     json.dumps(["cafetería"]), json.dumps(["cine independiente", "cine arte"]),
     4.6764, -74.0485,
     "Cine de arte e independiente con programación diversa de películas internacionales",
     None, None),

    (15, "Cine Colombia Andino", "Cra. 11 #82-01", "El Nogal", "entretenimiento", "urbano",
     json.dumps([]), json.dumps(["cine comercial", "salas premium"]),
     4.6684, -74.0530,
     "Complejo de cine moderno con estrenos nacionales e internacionales",
     None, None),

    (16, "Cine Tonalá", "Cra. 6 #35-37", "La Candelaria", "entretenimiento", "urbano",
     json.dumps(["bar", "restaurante"]), json.dumps(["cine independiente", "eventos culturales"]),
     4.6248, -74.0667,
     "Espacio cultural que combina cine alternativo, música y gastronomía",
     None, None),

    (17, "Andrés Carne de Res", "Calle 3 #11A-56", "Chapinero", "gastronomía", "urbano",
     json.dumps(["bar", "discoteca"]), json.dumps(["restaurante típico", "espectáculos en vivo"]),
     4.6411, -74.0620,
     "Restaurante icónico con comida típica colombiana y ambiente festivo",
     None, None),

    (18, "La Puerta Falsa", "Calle 11 #6-50", "La Candelaria", "gastronomía", "urbano",
     json.dumps([]), json.dumps(["platos típicos", "ajiaco", "tamales"]),
     4.5983, -74.0732,
     "Restaurante tradicional famoso por sus platos típicos bogotanos",
     None, None),

    (19, "El Cielo", "Calle 70 #4-47", "Chicó", "gastronomía", "urbano",
     json.dumps([]), json.dumps(["alta cocina", "menú degustación"]),
     4.6552, -74.0560,
     "Restaurante de autor que ofrece experiencias culinarias innovadoras",
     None, None),

    (20, "Parque de los Novios", "Cra. 60 #63-61", "Teusaquillo", "recreación", "urbano",
     json.dumps([]), json.dumps(["lagos", "paseos en bote", "zonas verdes"]),
     4.6591, -74.0907,
     "Parque con lagos, senderos y espacios para actividades recreativas",
     None, None),

    (21, "Parque Natural Chingaza", None, "Cundinamarca", "naturaleza", "natural",
     json.dumps([]), json.dumps(["senderismo", "avistamiento de fauna"]),
     4.6850, -73.7517,
     "Parque natural que protege páramos y ecosistemas andinos",
     None, None),

    (22, "Parque de la 93", "Cra. 13 #93A-53", "Chicó", "entretenimiento", "urbano",
     json.dumps(["restaurantes", "bares"]), json.dumps(["eventos culturales", "conciertos"]),
     4.6762, -74.0489,
     "Zona moderna con restaurantes, cafés y espacios para eventos",
     None, None),

    (23, "Zona T", "Calle 82 #12-35", "Chicó", "entretenimiento", "urbano",
     json.dumps(["bares", "discotecas", "restaurantes"]), json.dumps(["vida nocturna"]),
     4.6679, -74.0535,
     "Área exclusiva de Bogotá con gran oferta gastronómica y de vida nocturna",
     None, None),

    (24, "Barrio Usaquén", None, "Usaquén", "cultura", "urbano",
     json.dumps(["cafeterías", "bares", "mercado artesanal"]), json.dumps(["ferias", "recorridos culturales"]),
     4.6938, -74.0300,
     "Barrio colonial con mercados artesanales, cafés y restaurantes tradicionales",
     None, None),

    
    (25, "Salitre Mágico", "Av. 68 #74-50", "Fontibón", "entretenimiento", "urbano",
     json.dumps(["restaurantes", "snacks"]), json.dumps(["atracciones mecánicas", "familia"]),
     4.6668, -74.1250,
     "Parque de diversiones con montañas rusas y atracciones para todas las edades",
     None, None),
    (26, "Parque Natural Chicaque", "Km 21 Vía Soacha-San Antonio del Tequendama", "Soacha", "naturaleza", "parque_natural",
     json.dumps(["restaurante El Refugio", "cafetería"]), json.dumps(["senderos de niebla", "canopy", "miradores", "camping", "cabañas"]),
     4.4958, -74.2833,
     "Parque natural de 300 hectáreas con bosque de niebla, 7 senderos de diferentes dificultades y fauna diversa",
     None, None),
    (27, "Embalse del Neusa", "Cogua, Cundinamarca", "Cogua", "naturaleza", "embalse",
     json.dumps(["restaurantes en zona"]), json.dumps(["deportes acuáticos", "caminatas", "camping", "pesca deportiva"]),
     5.0833, -73.9667,
     "Embalse natural ideal para deportes acuáticos, caminatas ecológicas y camping, rodeado de páramo",
     None, None),
    (28, "Salto del Tequendama", "Soacha - San Antonio del Tequendama", "Soacha", "naturaleza", "cascada_natural",
     json.dumps(["restaurantes", "ventas ambulantes"]), json.dumps(["mirador", "museo", "fotografía", "senderismo corto"]),
     4.5167, -74.2833,
     "Cascada natural de 157 metros de altura con mirador y museo, importante atractivo natural histórico",
     None, None),
    (29, "Parque Mundo Aventura", "Calle 63 # 69-06", "Fontibón", "aventura", "parque_tematico",
     json.dumps(["restaurantes", "cafeterías", "food court"]), json.dumps(["montañas rusas", "juegos extremos", "simuladores", "torre libre", "karts", "paintball"]),
     4.6472, -74.1125,
     "Parque temático de aventura más grande de Bogotá con 27 atracciones, montañas rusas y actividades extremas para toda la familia",
     None, None),
    (30, "Boulder Climbing Gym", "Calle 85 # 15-32", "Chapinero", "aventura", "escalada_indoor",
     json.dumps(["cafetería", "smoothie bar"]), json.dumps(["escalada deportiva", "boulder", "cursos escalada", "alquiler equipos", "competencias"]),
     4.6722, -74.0556,
     "Gimnasio de escalada indoor con paredes de hasta 12 metros, rutas para principiantes y expertos, cursos certificados",
     None, None),
    (31, "Roca Solid Climbing", "Carrera 11 # 95-07", "Chapinero", "aventura", "escalada_indoor",
     json.dumps(["cafetería"]), json.dumps(["escalada deportiva", "boulder", "yoga", "entrenamiento funcional", "fiestas temáticas"]),
     4.6781, -74.0594,
     "Centro de escalada con más de 100 rutas de diferentes grados de dificultad, programas de entrenamiento y eventos",
     None, None),
    (32, "Paintball Zone Bogotá", "Carrera 68D # 75-50", "Engativá", "aventura", "paintball",
     json.dumps(["cafetería", "zona BBQ"]), json.dumps(["paintball", "laser tag", "archery combat", "team building", "fiestas"]),
     4.6694, -74.1042,
     "Campo de paintball cubierto con múltiples escenarios urbanos, equipamiento profesional y actividades grupales",
     None, None),
    (33, "Combat Zone", "Autopista Norte # 106-38", "Suba", "aventura", "paintball",
     json.dumps(["restaurante"]), json.dumps(["paintball profesional", "airsoft", "tactical training", "alquiler equipos completos"]),
     4.7056, -74.0528,
     "Centro especializado en combate táctico con escenarios realistas y entrenamientos militares urbanos",
     None, None),
    (34, "Go Karts Indoor Bogotá", "Calle 116 # 70-02", "Suba", "aventura", "karting_indoor",
     json.dumps(["cafetería", "bar"]), json.dumps(["karting indoor", "pista cubierta 800m", "karts eléctricos", "cronometraje", "eventos"]),
     4.6972, -74.0917,
     "Pista de karting cubierta con karts eléctricos de alta velocidad, cronometraje digital y competencias semanales",
     None, None),
    (35, "VR Park Bogotá", "Centro Comercial Gran Estación", "Teusaquillo", "aventura", "realidad_virtual",
     json.dumps(["food court CC"]), json.dumps(["realidad virtual", "simuladores", "escape rooms VR", "juegos multijugador"]),
     4.6361, -74.0833,
     "Parque de realidad virtual con más de 30 experiencias inmersivas, simuladores de vuelo y aventuras extremas",
     None, None),
    (36, "Simuladores F1 Bogotá", "Carrera 15 # 88-64", "Chapinero", "aventura", "simuladores",
     json.dumps(["bar deportivo"]), json.dumps(["simuladores F1", "competencias", "ligas virtuales", "alquiler por horas"]),
     4.6750, -74.0556,
     "Centro especializado en simulación de carreras con cabinas profesionales y competencias de automovilismo virtual",
     None, None),
    (37, "Túnel de Viento Bogotá", "Calle 127 # 54-18", "Suba", "aventura", "vuelo_indoor",
     json.dumps(["cafetería"]), json.dumps(["simulador paracaidismo", "túnel de viento", "cursos vuelo", "fiestas extremas"]),
     4.7125, -74.0806,
     "Túnel de viento vertical para simulación de paracaidismo y vuelo libre, experiencia segura de caída libre",
     None, None),
    (38, "Skate Park La Florida", "Carrera 7 Este # 151-20", "Usaquén", "aventura", "skate_park",
     json.dumps(["ventas ambulantes"]), json.dumps(["skateboarding", "BMX", "scooter", "patines", "competencias"]),
     4.7275, -74.0306,
     "Parque público de patinaje extremo con bowls, rampas y obstáculos para skateboarding y BMX",
     None, None),
    (39, "Skate Zone Bogotá", "Calle 94 # 47-15", "Chapinero", "aventura", "skate_park",
     json.dumps(["snack bar"]), json.dumps(["skateboarding", "longboard", "clases", "alquiler equipos", "reparaciones"]),
     4.6772, -74.0522,
     "Parque cubierto de skateboarding con tienda especializada, clases para principiantes y reparación de equipos",
     None, None),
    (40, "Club de Tiro Bogotá", "Autopista Norte # 148-39", "Usaquén", "aventura", "tiro_deportivo",
     json.dumps(["restaurante club"]), json.dumps(["tiro deportivo", "tiro con arco", "cursos certificados", "competencias", "alquiler armas"]),
     4.7306, -74.0472,
     "Club deportivo especializado en tiro de precisión con pistolas y rifles, instructores certificados y competencias",
     None, None),
    (41, "Archery Combat Bogotá", "Carrera 30 # 45-78", "Teusaquillo", "aventura", "tiro_arco",
     json.dumps(["cafetería"]), json.dumps(["tiro con arco", "archery tag", "competencias", "cursos básicos", "fiestas grupales"]),
     4.6361, -74.0889,
     "Centro de tiro con arco deportivo y combate con flechas foam, actividad grupal y competencias regulares",
     None, None),
    (42, "Parkour Academy Bogotá", "Calle 72 # 10-34", "Chapinero", "aventura", "parkour",
     json.dumps(["smoothie bar"]), json.dumps(["parkour", "free running", "acrobacias", "entrenamientos", "competencias"]),
     4.6578, -74.0583,
     "Academia especializada en parkour y free running con obstáculos profesionales y entrenamientos progresivos",
     None, None),
    (43, "Fight Club Bogotá", "Carrera 68 # 53-45", "Engativá", "aventura", "deportes_combate",
     json.dumps(["protein bar"]), json.dumps(["MMA", "kickboxing", "muay thai", "boxeo", "brazilian jiu-jitsu", "competencias"]),
     4.6583, -74.1000,
     "Centro de artes marciales mixtas y deportes de combate con entrenamientos intensivos y preparación competitiva",
     None, None),
    (44, "Aquapark Bogotá", "Autopista Sur # 38-66", "Tunjuelito", "aventura", "parque_acuatico",
     json.dumps(["restaurante", "snack bars"]), json.dumps(["toboganes extremos", "piscina de olas", "río lento", "juegos acuáticos"]),
     4.5778, -74.1333,
     "Parque acuático con toboganes de alta velocidad, piscina de olas artificial y actividades acuáticas extremas",
     None, None),
    (45, "Relájate Spa", "Calle 134A # 19-75", "Usaquén", "bienestar", "spa_premium",
     json.dumps(["té relajante", "aguas aromáticas"]), json.dumps(["terapias alternativas", "masajes", "tratamientos faciales", "aromaterapia", "hidroterapia"]),
     4.7194, -74.0556,
     "Spa especializado en terapias alternativas de belleza, salud y bienestar en el norte de Bogotá con ambiente exclusivo",
     None, None),
    (46, "Kanaiwa Wellness & Spa", "Carrera 11 # 93-67", "Chapinero", "bienestar", "spa_premium",
     json.dumps(["bar de jugos", "infusiones"]), json.dumps(["tratamientos faciales", "masajes terapéuticos", "hidroterapia", "circuitos de agua", "sauna"]),
     4.6764, -74.0581,
     "Centro de wellness integral con tratamientos faciales, masajes especializados y circuitos de hidroterapia completos",
     None, None),
    (47, "AR SPA Hotel ES", "Av. Carrera 60 # 22-99", "Teusaquillo", "bienestar", "spa_hotel",
     json.dumps(["servicio a la habitación", "minibar"]), json.dumps(["masajes relajantes", "tratamientos corporales", "faciales", "sauna", "jacuzzi"]),
     4.6278, -74.0972,
     "Spa exclusivo de hotel con ambiente íntimo y tratamientos personalizados de alta calidad",
     None, None),
    (48, "Bogotá Plaza Hotel Spa", "Calle 100 # 18A-30", "Chapinero", "bienestar", "spa_hotel",
     json.dumps(["room service", "restaurante hotel"]), json.dumps(["saunas", "circuito de agua", "masajes terapéuticos", "jacuzzis", "cabinas de relajación"]),
     4.6847, -74.0556,
     "Spa de hotel diseñado para relajación total con saunas, circuito de agua y cabinas especializadas en masajes",
     None, None),
    (49, "Wellness Spa Movil Center", "Carrera 15 # 88-02", "Chapinero", "bienestar", "centro_masajes",
     json.dumps(["agua aromática", "té de hierbas"]), json.dumps(["masaje wellness", "aromaterapia", "masajes terapéuticos", "relajación profunda"]),
     4.6750, -74.0556,
     "Centro premiado como mejor spa de Sudamérica, especializado en masajes con aromaterapia y técnicas de relajación",
     None, None),
    (50, "Thai Massage Center", "Calle 85 # 11-96", "Chapinero", "bienestar", "centro_masajes",
     json.dumps(["té tailandés"]), json.dumps(["masaje tailandés tradicional", "reflexología", "masaje con piedras calientes", "stretching"]),
     4.6722, -74.0556,
     "Centro especializado en masajes tailandeses tradicionales con terapeutas certificados y técnicas auténticas",
     None, None),
    (51, "Shiatsu Center Bogotá", "Carrera 13 # 79-45", "Chapinero", "bienestar", "centro_masajes",
     json.dumps(["infusiones orientales"]), json.dumps(["masaje shiatsu", "acupresión", "digitopuntura", "terapia japonesa"]),
     4.6653, -74.0575,
     "Centro especializado en técnicas de masaje japonés shiatsu y terapias orientales de presión",
     None, None),
    (52, "Yoga Factory", "Calle 79B # 7-94", "Chapinero", "bienestar", "centro_yoga",
     json.dumps(["smoothie bar", "jugos naturales"]), json.dumps(["clases yoga", "meditación", "pilates", "aerial yoga", "workshops"]),
     4.6639, -74.0556,
     "Estudio integral de yoga con diferentes modalidades, clases de meditación y workshops de bienestar",
     None, None),
    (53, "Centro de Meditación Dharma", "Carrera 7 # 72-84", "Chapinero", "bienestar", "centro_meditacion",
     json.dumps(["té de meditación"]), json.dumps(["meditación guiada", "mindfulness", "retiros urbanos", "cursos budismo"]),
     4.6583, -74.0556,
     "Centro dedicado a la práctica de meditación y mindfulness con programas estructurados y retiros",
     None, None),
    (54, "Bikram Yoga Bogotá", "Calle 93A # 11-27", "Chapinero", "bienestar", "centro_yoga",
     json.dumps(["agua alcalina", "bebidas isotónicas"]), json.dumps(["hot yoga", "bikram yoga", "yoga terapéutico", "clases calor"]),
     4.6764, -74.0556,
     "Estudio especializado en yoga con calor, bikram yoga y modalidades terapéuticas en ambiente climatizado",
     None, None),
    (55, "Centro Holístico Bogotá", "Carrera 11 # 86-32", "Chapinero", "bienestar", "terapias_alternativas",
     json.dumps(["jugos detox", "smoothies"]), json.dumps(["acupuntura", "homeopatía", "flores de bach", "reiki", "cristaloterapia"]),
     4.6708, -74.0556,
     "Centro integral de medicina alternativa con acupuntura, homeopatía y terapias energéticas",
     None, None),
    (56, "Reiki Center Bogotá", "Calle 67 # 9-85", "Chapinero", "bienestar", "terapias_energeticas",
     json.dumps(["agua energizada"]), json.dumps(["reiki", "sanación energética", "limpia áurica", "terapia con cristales"]),
     4.6500, -74.0556,
     "Centro especializado en terapias energéticas, reiki y sanación holística con maestros certificados",
     None, None),
    (57, "Termas Urbanas Bogotá", "Calle 127 # 21-10", "Usaquén", "bienestar", "termas",
     json.dumps(["bar saludable", "smoothies"]), json.dumps(["sauna finlandés", "baño turco", "jacuzzis", "piscinas termales", "duchas aromáticas"]),
     4.7083, -74.0528,
     "Complejo de termas urbanas con saunas, jacuzzis y piscinas de diferentes temperaturas para relajación total",
     None, None),
    (58, "Sauna Club Chapinero", "Carrera 13 # 67-07", "Chapinero", "bienestar", "sauna",
     json.dumps(["hidratación incluida"]), json.dumps(["sauna seco", "sauna húmedo", "duchas frías", "área relajación"]),
     4.6486, -74.0575,
     "Club de saunas tradicionales con diferentes temperaturas y espacios de relajación post-sauna",
     None, None),
    (59, "Zen Beauty Spa", "Calle 109 # 15-33", "Chapinero", "bienestar", "spa_belleza",
     json.dumps(["detox drinks", "agua de coco"]), json.dumps(["tratamientos faciales", "limpiezas profundas", "anti-aging", "relajación facial"]),
     4.6917, -74.0556,
     "Spa de belleza con enfoque en relajación, tratamientos faciales anti-edad y terapias de rejuvenecimiento",
     None, None),
    (60, "Beauty & Wellness", "Calle 85 # 19A-33", "Chapinero", "bienestar", "spa_belleza",
     json.dumps(["jugos antioxidantes"]), json.dumps(["tratamientos corporales", "envolturas", "exfoliaciones", "masajes reductivos"]),
     4.6722, -74.0556,
     "Centro de belleza integral con tratamientos corporales, envolturas relajantes y terapias reductivas",
     None, None),
    (61, "Bodytech Premium Spa", "Calle 94 # 15-32", "Chapinero", "bienestar", "gimnasio_spa",
     json.dumps(["protein bar", "smoothie station"]), json.dumps(["gimnasio", "spa", "sauna", "jacuzzi", "masajes post-entrenamiento"]),
     4.6772, -74.0556,
     "Gimnasio premium con zona de spa incluida, saunas, jacuzzis y servicios de masajes especializados",
     None, None),
    (62, "Smart Fit Wellness", "Carrera 15 # 123-30", "Usaquén", "bienestar", "gimnasio_spa",
     json.dumps(["bar de proteínas"]), json.dumps(["entrenamiento funcional", "spa", "hidroterapia", "recuperación muscular"]),
     4.7056, -74.0556,
     "Gimnasio con zona wellness integrada para recuperación muscular y relajación post-entrenamiento",
     None, None),
    (63, "Float Center Bogotá", "Calle 76 # 11-37", "Chapinero", "bienestar", "flotacion",
     json.dumps(["té relajante post-flotación"]), json.dumps(["tanques flotación", "terapia sal epsom", "meditación profunda", "aislamiento sensorial"]),
     4.6625, -74.0556,
     "Centro especializado en terapia de flotación con tanques de sal de epsom para relajación profunda y meditación",
     None, None),
    (64, "El Chato", "Carrera 4A # 70-10", "Chapinero", "gastronomia", "alta_cocina",
     json.dumps(["cocina de autor colombiana", "menú degustación"]), json.dumps(["cocina molecular", "ingredientes locales", "menú estacional", "maridajes", "reservas"]),
     4.6542, -74.0639,
     "Restaurante reconocido como el mejor de Colombia y tercero de Latinoamérica según The World's 50 Best, especializado en cocina de autor con ingredientes colombianos",
     None, None),
    (65, "Leo Cocina y Cava", "Carrera 4A # 70-05", "Chapinero", "gastronomia", "alta_cocina",
     json.dumps(["cocina internacional", "cava de vinos"]), json.dumps(["menú degustación", "sommelier", "cocina abierta", "cava premium", "eventos privados"]),
     4.6540, -74.0640,
     "Restaurante de alta cocina con reconocimiento internacional, cava espectacular y cocina abierta en el corazón de la Zona G",
     None, None),
    (66, "Criterión", "Calle 69A # 5-75", "Chapinero", "gastronomia", "alta_cocina",
     json.dumps(["cocina francesa contemporánea"]), json.dumps(["técnicas francesas", "ingredientes colombianos", "menú degustación", "carta de vinos", "ambiente elegante"]),
     4.6514, -74.0653,
     "Restaurante francés contemporáneo que combina técnicas clásicas con ingredientes locales, ambiente sofisticado en casa republicana",
     None, None),
    (67, "Divino Bar de Tapas", "Carrera 5 # 70-04", "Chapinero", "gastronomia", "bar_restaurante",
     json.dumps(["tapas españolas", "vinos españoles"]), json.dumps(["tapas auténticas", "jamones ibéricos", "quesos", "carta de vinos", "ambiente casual"]),
     4.6536, -74.0650,
     "Bar de tapas auténtico español en la Zona G, especializado en jamones ibéricos, quesos y vinos de España",
     None, None),
    (68, "Andrés Carne de Res", "Carrera 3 # 71-17", "Chapinero", "gastronomia", "parrilla_show",
     json.dumps(["parrilla colombiana", "carnes premium"]), json.dumps(["show en vivo", "música", "decoración extravagante", "carnes a la parrilla", "ambiente festivo"]),
     4.6556, -74.0669,
     "Icónico restaurante parrilla con show en vivo, decoración extravagante y ambiente festivo, emblema de la gastronomía bogotana",
     None, None),
    (69, "Wok", "Calle 93A # 13-65", "Chapinero", "gastronomia", "fusion_asiatica",
     json.dumps(["cocina asiática fusion"]), json.dumps(["wok", "sushi", "dim sum", "cocteles asiáticos", "ambiente moderno"]),
     4.6767, -74.0556,
     "Restaurante de cocina asiática fusion en la Zona Rosa, especializado en wok, sushi fresco y cocteles creativos",
     None, None),
    (70, "Restaurante Matiz", "Calle 93B # 13-24", "Chapinero", "gastronomia", "cocina_colombiana",
     json.dumps(["cocina colombiana contemporánea"]), json.dumps(["ingredientes regionales", "técnicas modernas", "menú degustación", "terraza"]),
     4.6769, -74.0556,
     "Cocina colombiana contemporánea que reivindica ingredientes y sabores regionales con técnicas modernas",
     None, None),
    (71, "Club Colombia", "Calle 93 # 13-54", "Chapinero", "gastronomia", "cocina_colombiana",
     json.dumps(["cocina tradicional colombiana"]), json.dumps(["platos típicos", "ambiente colonial", "música en vivo", "terraza", "eventos"]),
     4.6764, -74.0556,
     "Restaurante dedicado a la cocina tradicional colombiana con ambiente colonial y música en vivo",
     None, None),
    (72, "Crepes & Waffles", "Carrera 11 # 82-01", "Chapinero", "gastronomia", "casual_internacional",
     json.dumps(["crepes dulces y salados", "helados artesanales"]), json.dumps(["menú familiar", "opciones vegetarianas", "postres", "ambiente acogedor"]),
     4.6692, -74.0556,
     "Cadena icónica colombiana especializada en crepes, waffles y helados artesanales, ambiente familiar",
     None, None),
    (73, "Café Tortoni", "Carrera 15 # 82-18", "Chapinero", "gastronomia", "cafe_argentino",
     json.dumps(["cocina argentina", "parrilla", "café especializado"]), json.dumps(["carnes argentinas", "empanadas", "café de especialidad", "ambiente porteño"]),
     4.6692, -74.0556,
     "Café y restaurante argentino con auténtica parrilla, empanadas caseras y café de especialidad",
     None, None),
    (74, "La Puerta Falsa", "Calle 11 # 6-50", "La Candelaria", "gastronomia", "tradicional_colombiana",
     json.dumps(["comida tradicional bogotana", "chocolate santafereño"]), json.dumps(["tamales", "chocolate con queso", "almojábanas", "ambiente histórico", "tradición familiar"]),
     4.5989, -74.0742,
     "Restaurante histórico desde 1816, especializado en comida tradicional bogotana, chocolate santafereño y tamales",
     None, None),
    (75, "Casa Vieja", "Carrera 10 # 26-50", "La Candelaria", "gastronomia", "tradicional_colombiana",
     json.dumps(["cocina criolla", "sopas tradicionales"]), json.dumps(["ajiaco bogotano", "sancocho", "fritanga", "ambiente colonial", "música típica"]),
     4.6078, -74.0758,
     "Restaurante de cocina criolla en casa colonial, especializado en ajiaco bogotano y platos tradicionales",
     None, None),
    (76, "Osaka", "Calle 119A # 6-10", "Chapinero", "gastronomia", "cocina_japonesa",
     json.dumps(["sushi premium", "cocina nikkei"]), json.dumps(["sushi bar", "robatayaki", "sake premium", "cocina abierta", "omakase"]),
     4.7000, -74.0556,
     "Restaurante japonés de alta calidad con sushi bar, robatayaki y experiencia omakase",
     None, None),
    (77, "Minimal", "Calle 70A # 5-13", "Chapinero", "gastronomia", "cocina_vegetariana",
     json.dumps(["cocina plant-based", "ingredientes orgánicos"]), json.dumps(["menú vegano", "ingredientes locales", "compost", "sostenibilidad", "cero residuos"]),
     4.6528, -74.0653,
     "Restaurante plant-based con enfoque sostenible, ingredientes orgánicos locales y filosofía cero residuos",
     None, None),
    (78, "Abasto", "Carrera 6 # 119B-52", "Usaquén", "gastronomia", "bistro_contemporaneo",
     json.dumps(["bistro contemporáneo", "mercado gourmet"]), json.dumps(["productos artesanales", "delicatessen", "vinos", "quesos", "ambiente de mercado"]),
     4.7014, -74.0306,
     "Bistro y mercado gourmet con productos artesanales, delicatessen, vinos y ambiente de mercado europeo",
     None, None),
    (79, "Demente Tapas Bar", "Carrera 6 # 116-50", "Usaquén", "gastronomia", "tapas_contemporaneas",
     json.dumps(["tapas contemporáneas", "cocteles de autor"]), json.dumps(["pequeños platos", "mixología", "ambiente nocturno", "terraza", "música"]),
     4.6972, -74.0306,
     "Bar de tapas contemporáneas con cocteles de autor y ambiente nocturno en el centro de Usaquén",
     None, None),
    (80, "Prudencia", "Carrera 4A # 57-52", "Chapinero", "gastronomia", "cocina_de_barrio",
     json.dumps(["cocina de barrio", "ingredientes de mercado"]), json.dumps(["menú cambiante", "productos frescos", "ambiente bohemio", "natural wines"]),
     4.6403, -74.0639,
     "Restaurante de cocina de barrio con menú que cambia según productos del mercado, ambiente bohemio",
     None, None),
    (81, "El Corral Gourmet", "Terminal Aeropuerto El Dorado", "Fontibón", "gastronomia", "hamburgueseria_gourmet",
     json.dumps(["hamburguesas gourmet", "carnes premium"]), json.dumps(["hamburguesas artesanales", "papas especiales", "malteadas", "servicio rápido"]),
     4.7017, -74.1464,
     "Hamburguesería gourmet colombiana con carnes premium y preparaciones artesanales",
     None, None),
    (82, "Salvo Patria", "Calle 27 # 5-22", "Teusaquillo", "gastronomia", "bar_restaurante",
     json.dumps(["cocina casual", "cervezas artesanales"]), json.dumps(["brunch", "cervezas craft", "música en vivo", "ambiente universitario", "terraza"]),
     4.6100, -74.0653,
     "Bar restaurante con ambiente universitario, cervezas artesanales, brunch y música en vivo",
     None, None),
    (83, "Café San Alberto", "Carrera 7 # 12C-28", "La Candelaria", "gastronomia", "cafe_especialidad",
     json.dumps(["café de especialidad", "postres artesanales"]), json.dumps(["café colombiano premium", "métodos de extracción", "baristas", "tostión propia"]),
     4.5997, -74.0758,
     "Café de especialidad con granos colombianos premium, diferentes métodos de extracción y tostión propia",
     None, None),
    (84, "Armando Records", "Calle 85 # 12-91", "Chapinero", "ocio", "bar_discoteca",
     json.dumps(["cocteles premium", "tapas gourmet"]), json.dumps(["música electrónica", "DJ internacionales", "terraza", "ambiente exclusivo", "reservas VIP"]),
     4.6722, -74.0556,
     "Icónico bar y discoteca de la Zona Rosa con música electrónica, DJ internacionales y ambiente exclusivo",
     None, None),
    (85, "Andrés DC", "Calle 82 # 12-21", "Chapinero", "ocio", "bar_show",
     json.dumps(["parrilla", "comida típica"]), json.dumps(["show en vivo", "música tropical", "ambiente festivo", "decoración extravagante", "baile"]),
     4.6694, -74.0556,
     "Extensión bogotana de Andrés Carne de Res con show en vivo, música tropical y ambiente festivo típico",
     None, None),
    (86, "Theatron", "Calle 58 # 10-18", "Chapinero", "ocio", "discoteca_multiple",
     json.dumps(["bar múltiple", "diferentes zonas"]), json.dumps(["14 bares en uno", "música variada", "karaoke", "drag shows", "ambiente diverso"]),
     4.6417, -74.0583,
     "Complejo nocturno con 14 bares temáticos diferentes, música variada y espectáculos en vivo",
     None, None),
    (87, "El Coq", "Carrera 14 # 82-16", "Chapinero", "ocio", "bar_cocktail",
     json.dumps(["cocteles de autor", "pequeños platos"]), json.dumps(["mixología premium", "ambiente íntimo", "música jazz", "terraza", "cocteles creativos"]),
     4.6694, -74.0556,
     "Bar de cocteles de autor con mixología premium, ambiente íntimo y música jazz en vivo",
     None, None),
    (88, "Centro Comercial Andino", "Carrera 11 # 82-71", "Chapinero", "ocio", "centro_comercial",
     json.dumps(["patio de comidas", "restaurantes"]), json.dumps(["cines", "tiendas premium", "eventos", "parqueadero", "zona wifi"]),
     4.6692, -74.0556,
     "Centro comercial premium en la Zona T con cines, tiendas de lujo y amplia oferta gastronómica",
     None, None),
    (89, "Unicentro Bogotá", "Autopista Norte # 232-35", "Usaquén", "ocio", "centro_comercial",
     json.dumps(["patio de comidas", "restaurantes diversos"]), json.dumps(["cines Cinemark", "bowling", "juegos", "tiendas", "supermercado", "eventos"]),
     4.7667, -74.0472,
     "Gran centro comercial del norte con cines, bowling, zona de juegos y amplia variedad de tiendas",
     None, None),
    (90, "Centro Comercial Santafé", "Calle 185 # 45-03", "Usaquén", "ocio", "centro_comercial",
     json.dumps(["plaza de comidas", "restaurantes temáticos"]), json.dumps(["cines", "zona de juegos", "supermercado", "tiendas", "eventos familiares"]),
     4.7472, -74.0528,
     "Centro comercial familiar con cines, zona de entretenimiento y eventos para toda la familia",
     None, None),
    (91, "Cinemateca de Bogotá", "Carrera 7 # 22-79", "La Candelaria", "ocio", "cine_arte",
     json.dumps(["cafetería cultural"]), json.dumps(["cine arte", "documentales", "películas independientes", "ciclos temáticos", "talleres"]),
     4.6058, -74.0758,
     "Centro de cine arte y cultura cinematográfica con programación especializada en cine independiente y documentales",
     None, None),
    (92, "Cine Colombia Andino", "Carrera 11 # 82-71", "Chapinero", "ocio", "multiplex",
     json.dumps(["snack bar", "dulcería"]), json.dumps(["salas premium", "tecnología IMAX", "últimos estrenos", "reserva online"]),
     4.6692, -74.0556,
     "Multiplex moderno con tecnología IMAX, salas premium y los últimos estrenos cinematográficos",
     None, None),
    (93, "Cosmic Bowling", "Centro Comercial Plaza Central", "Fontibón", "ocio", "bowling",
     json.dumps(["snack bar", "pizzas"]), json.dumps(["pistas bowling", "música", "luces neón", "fiestas", "eventos corporativos"]),
     4.6472, -74.1125,
     "Centro de bowling con ambiente cósmico, música y luces neón, ideal para fiestas y eventos",
     None, None),
    (94, "Strike Bowling", "Centro Comercial Unicentro", "Usaquén", "ocio", "bowling",
     json.dumps(["restaurante", "bar deportivo"]), json.dumps(["10 pistas bowling", "billar", "arcade", "eventos", "ligas"]),
     4.7667, -74.0472,
     "Moderno centro de bowling con 10 pistas, juegos arcade y bar deportivo",
     None, None),
    (95, "BBC (Bogotá Beer Company)", "Calle 93B # 13-29", "Chapinero", "ocio", "brewpub",
     json.dumps(["cerveza artesanal", "comida casual"]), json.dumps(["cervezas propias", "música en vivo", "eventos deportivos", "terraza", "ambiente casual"]),
     4.6769, -74.0556,
     "Brewpub con cervezas artesanales propias, música en vivo y ambiente casual para ver deportes",
     None, None),
    (96, "Pub Quiz", "Carrera 5 # 70-10", "Chapinero", "ocio", "pub_quiz",
     json.dumps(["comida de pub", "cervezas internacionales"]), json.dumps(["trivia nocturna", "quiz temáticos", "música rock", "ambiente británico"]),
     4.6536, -74.0653,
     "Pub británico con noches de trivia, quiz temáticos y ambiente rockero tradicional",
     None, None),
    (97, "Karaoke Time", "Calle 85 # 15-18", "Chapinero", "ocio", "karaoke",
     json.dumps(["cocteles", "picadas"]), json.dumps(["cabinas privadas", "karaoke grupal", "música variada", "fiestas", "eventos"]),
     4.6722, -74.0556,
     "Centro de karaoke con cabinas privadas, música variada y ambiente festivo para grupos",
     None, None),
    (98, "Hard Rock Café", "Calle 94 # 11-30", "Chapinero", "ocio", "bar_tematico",
     json.dumps(["comida americana", "burgers gourmet"]), json.dumps(["música rock", "memorabilia", "conciertos", "eventos", "merchandising"]),
     4.6772, -74.0556,
     "Bar temático de rock con memorabilia musical, comida americana y eventos de música en vivo",
     None, None),
    (99, "Casino Royal Yak", "Carrera 15 # 93-46", "Chapinero", "ocio", "casino",
     json.dumps(["restaurante", "bar premium"]), json.dumps(["ruleta", "blackjack", "poker", "tragamonedas", "eventos privados"]),
     4.6764, -74.0556,
     "Casino premium con juegos de mesa, tragamonedas y ambiente elegante en la Zona Rosa",
     None, None),
    (100, "Bingo Millonario", "Calle 72 # 10-34", "Chapinero", "ocio", "bingo",
     json.dumps(["cafetería", "snacks"]), json.dumps(["bingo tradicional", "bingo electrónico", "premios", "ambiente familiar"]),
     4.6578, -74.0583,
     "Sala de bingo con modalidades tradicional y electrónica, premios atractivos y ambiente familiar",
     None, None),
    (101, "Salitre Mágico", "Carrera 68 # 63-60", "Teusaquillo", "ocio", "parque_diversiones",
     json.dumps(["restaurantes", "cafeterías", "heladerías"]), json.dumps(["juegos mecánicos", "montaña rusa", "juegos familiares", "eventos", "shows"]),
     4.6458, -74.0986,
     "Parque de diversiones tradicional con juegos mecánicos, montaña rusa y entretenimiento para toda la familia",
     None, None),
    (102, "Escape Room Bogotá", "Calle 116 # 7-45", "Chapinero", "ocio", "escape_room",
     json.dumps(["snacks", "bebidas"]), json.dumps(["salas temáticas", "retos mentales", "trabajo en equipo", "diferentes dificultades"]),
     4.6972, -74.0556,
     "Centro de escape rooms con salas temáticas y diferentes niveles de dificultad para grupos",
     None, None),
    (103, "Laser Tag Arena", "Carrera 30 # 45-12", "Teusaquillo", "ocio", "laser_tag",
     json.dumps(["snack bar"]), json.dumps(["laser tag", "combate láser", "equipos", "torneos", "fiestas grupales"]),
     4.6361, -74.0889,
     "Arena de laser tag con equipamiento profesional, torneos y ambiente de combate futurista",
     None, None),
    (104, "Quiebracanto", "Carrera 5 # 57-28", "Chapinero", "ocio", "bar_alternativo",
     json.dumps(["cocteles creativos", "tapas"]), json.dumps(["música alternativa", "indie", "rock", "ambiente bohemio", "arte local"]),
     4.6403, -74.0653,
     "Bar alternativo con música indie y rock, ambiente bohemio y apoyo al arte local",
     None, None),
    (105, "Salomé Pagana", "Calle 55 # 4A-46", "Chapinero", "ocio", "bar_cultural",
     json.dumps(["cocteles de autor", "comida fusión"]), json.dumps(["música experimental", "arte performances", "eventos culturales", "ambiente underground"]),
     4.6375, -74.0639,
     "Bar cultural con música experimental, performances artísticas y ambiente underground creativo",
     None, None),
]

# -------------------------
# INICIALIZACIÓN BD
# -------------------------
def init_database():
    conn = sqlite3.connect('bogota_turismo.db')
    cursor = conn.cursor()

    # Tabla de ubicaciones (con nuevos campos precio_aprox y rating)
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS ubicaciones (
        id INTEGER PRIMARY KEY,
        nombre TEXT NOT NULL,
        direccion TEXT,
        localidad TEXT,
        categoria TEXT,
        tipo TEXT,
        gastronomia TEXT,
        servicios TEXT,
        latitud REAL,
        longitud REAL,
        descripcion TEXT,
        precio_aprox REAL,
        rating REAL
    )
    ''')

    # Tabla de consultas
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS consultas_usuarios (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        usuario_id TEXT,
        ubicacion_id INTEGER,
        timestamp DATETIME,
        tipo_consulta TEXT,
        FOREIGN KEY (ubicacion_id) REFERENCES ubicaciones (id)
    )
    ''')

    # asegurar columnas si BD antigua (ALTER TABLE si faltan)
    # Lista de columnas esperadas
    cursor.execute("PRAGMA table_info('ubicaciones')")
    cols = [r[1] for r in cursor.fetchall()]
    if 'precio_aprox' not in cols:
        try:
            cursor.execute("ALTER TABLE ubicaciones ADD COLUMN precio_aprox REAL")
        except Exception as e:
            logger.warning("No se pudo añadir columna precio_aprox: %s", e)
    if 'rating' not in cols:
        try:
            cursor.execute("ALTER TABLE ubicaciones ADD COLUMN rating REAL")
        except Exception as e:
            logger.warning("No se pudo añadir columna rating: %s", e)

    # Insertar ubicaciones base (INSERT OR IGNORE)
    cursor.executemany('''
    INSERT OR IGNORE INTO ubicaciones
    (id, nombre, direccion, localidad, categoria, tipo, gastronomia, servicios, latitud, longitud, descripcion, precio_aprox, rating)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', ubicaciones_base)

    # Rellenar valores precio_aprox y rating determinísticos si NULL
    cursor.execute("SELECT id, nombre, categoria, precio_aprox, rating FROM ubicaciones")
    rows = cursor.fetchall()
    updated = 0
    for r in rows:
        _id, nombre, categoria, precio, rating = r
        if precio is None or rating is None:
            p, rt = deterministic_price_and_rating(f"{_id}-{nombre}", categoria or "")
            cursor.execute("UPDATE ubicaciones SET precio_aprox = ?, rating = ? WHERE id = ?", (p, rt, _id))
            updated += 1

    conn.commit()
    conn.close()
    logger.info("DB inicializada. Ubicaciones insertadas/actualizadas: %d", len(ubicaciones_base))

# -------------------------
# FASTAPI APP
# -------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_database()
    logger.info("Base de datos inicializada con ubicaciones turísticas")
    yield
    logger.info("Aplicación cerrada")

app = FastAPI(
    title="Travel Bogotá API",
    description="API para información turística de Bogotá D.C.",
    version="1.1.0",
    lifespan=lifespan
)

# Configurar CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 👈 Permite todas las URLs (para pruebas)
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# -------------------------
# ENDPOINTS
# -------------------------
@app.get("/")
async def root():
    return {"message": "Bogotá Turismo API - Bienvenido"}

@app.get("/ubicaciones", response_model=List[Ubicacion])
async def buscar_ubicaciones(filtros: FiltroBusqueda = Depends()):
    conn = sqlite3.connect('bogota_turismo.db')
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    query = "SELECT * FROM ubicaciones WHERE 1=1"
    params = []

    if filtros.localidad:
        query += " AND localidad = ?"
        params.append(filtros.localidad)

    if filtros.categoria:
        query += " AND categoria = ?"
        params.append(filtros.categoria)

    if filtros.tipo:
        query += " AND tipo = ?"
        params.append(filtros.tipo)

    cursor.execute(query, params)
    resultados = cursor.fetchall()

    ubicaciones = []
    for row in resultados:
        ubicacion = dict(row)
        ubicacion['gastronomia'] = json.loads(ubicacion['gastronomia']) if ubicacion.get('gastronomia') else []
        ubicacion['servicios'] = json.loads(ubicacion['servicios']) if ubicacion.get('servicios') else []
        # asegurar campos nuevos
        ubicacion['precio_aprox'] = ubicacion.get('precio_aprox', None)
        ubicacion['rating'] = ubicacion.get('rating', None)
        ubicaciones.append(ubicacion)

    conn.close()
    return ubicaciones

@app.post("/consulta")
async def registrar_consulta(consulta: ConsultaUsuario):
    conn = sqlite3.connect('bogota_turismo.db')
    cursor = conn.cursor()
    cursor.execute('''
    INSERT INTO consultas_usuarios (usuario_id, ubicacion_id, timestamp, tipo_consulta)
    VALUES (?, ?, ?, ?)
    ''', (
        consulta.usuario_id,
        consulta.ubicacion_id,
        consulta.timestamp.isoformat(),
        consulta.tipo_consulta
    ))
    conn.commit()
    conn.close()
    return {"message": "Consulta registrada exitosamente"}

@app.get("/tendencias")
async def obtener_tendencias():
    conn = sqlite3.connect('bogota_turismo.db')
    cursor = conn.cursor()
    cursor.execute('''
    SELECT u.id, u.nombre, COUNT(c.id) as consultas
    FROM ubicaciones u
    LEFT JOIN consultas_usuarios c ON u.id = c.ubicacion_id
    GROUP BY u.id
    ORDER BY consultas DESC
    LIMIT 10
    ''')
    tendencias = cursor.fetchall()

    # adicional: distribución por categoria top
    cursor.execute('''
    SELECT categoria, COUNT(c.id) as cnt
    FROM ubicaciones u
    LEFT JOIN consultas_usuarios c ON u.id = c.ubicacion_id
    GROUP BY categoria
    ORDER BY cnt DESC
    ''')
    by_cat = cursor.fetchall()

    conn.close()
    return {
        "top_ubicaciones": [
            {"id": row[0], "nombre": row[1], "consultas": row[2]}
            for row in tendencias
        ],
        "por_categoria": [{"categoria": r[0], "consultas": r[1]} for r in by_cat],
        "fecha_consulta": datetime.now().isoformat()
    }

@app.get("/estadisticas")
async def estadisticas():
    conn = sqlite3.connect('bogota_turismo.db')
    cursor = conn.cursor()

    # total visitas
    cursor.execute("SELECT COUNT(*) FROM consultas_usuarios")
    total_visitas = cursor.fetchone()[0] or 0

    # visitas por ubicacion (top 10)
    cursor.execute('''
    SELECT u.id, u.nombre, u.categoria, COUNT(c.id) as visitas
    FROM ubicaciones u
    LEFT JOIN consultas_usuarios c ON u.id = c.ubicacion_id
    GROUP BY u.id
    ORDER BY visitas DESC
    LIMIT 10
    ''')
    top = [{"id": r[0], "nombre": r[1], "categoria": r[2], "visitas": r[3]} for r in cursor.fetchall()]

    # promedio rating global
    cursor.execute("SELECT AVG(rating) FROM ubicaciones WHERE rating IS NOT NULL")
    avg_rating = cursor.fetchone()[0] or 0.0

    # distribución por categoria
    cursor.execute('''
    SELECT categoria, COUNT(*) as cantidad, AVG(precio_aprox) as precio_promedio
    FROM ubicaciones
    GROUP BY categoria
    ''')
    dist_cat = [{"categoria": r[0], "cantidad": r[1], "precio_promedio": round(r[2] or 0,0)} for r in cursor.fetchall()]

    # economía: rango precios (min,max,avg)
    cursor.execute('SELECT MIN(precio_aprox), MAX(precio_aprox), AVG(precio_aprox) FROM ubicaciones')
    econom = cursor.fetchone()
    economia = {
        "min_precio": round(econom[0] or 0, 0),
        "max_precio": round(econom[1] or 0, 0),
        "avg_precio": round(econom[2] or 0, 0)
    }

    # tendencia temporal (consultas por hora)
    cursor.execute('SELECT timestamp FROM consultas_usuarios')
    timestamps = [r[0] for r in cursor.fetchall()]
    horas = {}
    for ts in timestamps:
        try:
            h = datetime.fromisoformat(ts).hour
        except Exception:
            # fallback parse
            h = datetime.strptime(ts.split('.')[0], "%Y-%m-%dT%H:%M:%S").hour
        horas[h] = horas.get(h, 0) + 1
    horas_list = [{"hora": k, "consultas": v} for k, v in sorted(horas.items())]

    conn.close()
    return {
        "total_visitas": total_visitas,
        "top_ubicaciones": top,
        "avg_rating": round(avg_rating, 1),
        "por_categoria": dist_cat,
        "economia": economia,
        "consultas_por_hora": horas_list,
        "fecha": datetime.now().isoformat()
    }

@app.get("/patrones")
async def patrones():
    conn = sqlite3.connect('bogota_turismo.db')
    cursor = conn.cursor()
    # top localidades por consultas
    cursor.execute('''
    SELECT u.localidad, COUNT(c.id) as cnt
    FROM consultas_usuarios c
    JOIN ubicaciones u ON c.ubicacion_id = u.id
    GROUP BY u.localidad
    ORDER BY cnt DESC
    LIMIT 6
    ''')
    localidades = [{"localidad": r[0] or "N/A", "consultas": r[1]} for r in cursor.fetchall()]

    # horas pico (top 3)
    cursor.execute("SELECT timestamp FROM consultas_usuarios")
    timestamps = [r[0] for r in cursor.fetchall()]
    horas = {}
    for ts in timestamps:
        try:
            h = datetime.fromisoformat(ts).hour
        except Exception:
            h = datetime.strptime(ts.split('.')[0], "%Y-%m-%dT%H:%M:%S").hour
        horas[h] = horas.get(h, 0) + 1
    sorted_horas = sorted(horas.items(), key=lambda x: x[1], reverse=True)
    horas_pico = [{"hora": h, "consultas": c} for h, c in sorted_horas[:3]]

    # recomendaciones de transporte (simple heurística)
    transporte = {
        "urbano": ["Transmilenio", "SITP", "Bicicleta", "A pie (zonas céntricas)"],
        "natural": ["Carro particular o compartido", "Tour organizado", "Transporte privado"],
        "general": ["Taxi / Apps (Beat, Didi, Uber cuando disponible)", "Bicicleta pública (zonas planas)"]
    }

    # patrones de tipo de plan según categoría (sugerencia)
    plan_sugerido = {
        "cultura": "Recorrido de medio día, ideal para parejas y estudiantes",
        "gastronomía": "Noche/Salida gastronómica, presupuesto medio-alto",
        "entretenimiento": "Plan nocturno o tarde con amigos",
        "naturaleza": "Excursión de día completo, llevar ropa cómoda",
        "recreación": "Plan familiar o picnic",
        "religión": "Visita guiada y tranquilidad",
        "educación": "Planes escolares o familiares"
    }

    conn.close()
    return {
        "localidades_top": localidades,
        "horas_pico": horas_pico,
        "recomendaciones_transporte": transporte,
        "plan_sugerido_por_categoria": plan_sugerido,
        "fecha": datetime.now().isoformat()
    }

@app.get("/rutas/{ubicacion_id}")
async def obtener_rutas(ubicacion_id: int, lat: Optional[float] = None, lon: Optional[float] = None):
    conn = sqlite3.connect('bogota_turismo.db')
    cursor = conn.cursor()
    cursor.execute("SELECT latitud, longitud, tipo FROM ubicaciones WHERE id = ?", (ubicacion_id,))
    row = cursor.fetchone()
    conn.close()
    transporte = {
        "transporte_publico": "Rutas disponibles: Transmilenio, SITP",
        "a_pie": "Tiempo estimado desde plaza central: 15 min",
        "bicicleta": "Ciclorutas disponibles en la zona",
        "estacionamiento": "Parqueaderos cercanos disponibles"
    }
    if row:
        lat_u, lon_u, tipo = row
        # si recibieron lat/lon del usuario, calcular distancia y sugerir transporte
        if lat is not None and lon is not None and lat_u is not None and lon_u is not None:
            dist_km = calcular_distancia(lat, lon, lat_u, lon_u)
            # heurística
            if dist_km < 1.2:
                transporte["sugerencia"] = "A pie o bicicleta (corto recorrido)"
            elif dist_km < 5:
                transporte["sugerencia"] = "Transmilenio / SITP / taxi"
            else:
                transporte["sugerencia"] = "Transporte privado o traslado programado"
        else:
            # sugiere por tipo de destino
            if tipo == 'natural':
                transporte["sugerencia"] = "Se recomienda transporte privado o tour (áreas naturales)"
            else:
                transporte["sugerencia"] = "Transmilenio / SITP / taxi funcionan bien"
    return transporte

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
