"""Clientes cadastrados. Todos são fictícios e existem só para a demonstração.

Os telefones e e-mails não existem de propósito: só têm zeros, e `example.com` é um
domínio reservado para exemplos. Assim, ninguém de verdade recebe um contato por engano.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Customer:
    id: str  # identifica o cliente nos arquivos da pasta `data`
    region: str
    name: str
    machine_type: str
    country: str
    country_code: str  # código ADM0_A3 do Natural Earth, que destaca o país no globo
    latitude_deg: float
    longitude_deg: float
    timezone: str  # nome no padrão IANA
    phone: str
    email: str
    fictional: bool = True

    @property
    def place(self) -> str:
        return f"{self.name} · {self.country}"

    @property
    def summary(self) -> str:
        return f"{self.machine_type} · {self.place}"


DEMO_CUSTOMERS = (
    Customer(
        id="mahatima",
        region="Ásia",
        name="Mahatima",
        machine_type="Secador de café",
        country="Índia",
        country_code="IND",
        latitude_deg=13.3,
        longitude_deg=75.8,
        timezone="Asia/Kolkata",
        phone="+91 00000 00000",
        email="mahatima@example.com",
    ),
    Customer(
        id="klaus-weber",
        region="Europa",
        name="Klaus Weber",
        machine_type="Compressor de ar",
        country="Alemanha",
        country_code="DEU",
        latitude_deg=51.0,
        longitude_deg=10.0,
        timezone="Europe/Berlin",
        phone="+49 000 0000000",
        email="klaus.weber@example.com",
    ),
    Customer(
        id="giulia-romano",
        region="Europa",
        name="Giulia Romano",
        machine_type="Prensa de azeite",
        country="Itália",
        country_code="ITA",
        latitude_deg=43.0,
        longitude_deg=12.5,
        timezone="Europe/Rome",
        phone="+39 000 0000000",
        email="giulia.romano@example.com",
    ),
    Customer(
        id="tiago-ferreira",
        region="Europa",
        name="Tiago Ferreira",
        machine_type="Moinho de cereais",
        country="Portugal",
        country_code="PRT",
        latitude_deg=39.6,
        longitude_deg=-8.6,
        timezone="Europe/Lisbon",
        phone="+351 000 000 000",
        email="tiago.ferreira@example.com",
    ),
    Customer(
        id="abebe-tadesse",
        region="África",
        name="Abebe Tadesse",
        machine_type="Despolpador de café",
        country="Etiópia",
        country_code="ETH",
        latitude_deg=8.0,
        longitude_deg=38.5,
        timezone="Africa/Addis_Ababa",
        phone="+251 00 000 0000",
        email="abebe.tadesse@example.com",
    ),
    Customer(
        id="thabo-nkosi",
        region="África",
        name="Thabo Nkosi",
        machine_type="Britador de minério",
        country="África do Sul",
        country_code="ZAF",
        latitude_deg=-27.0,
        longitude_deg=26.0,
        timezone="Africa/Johannesburg",
        phone="+27 00 000 0000",
        email="thabo.nkosi@example.com",
    ),
    Customer(
        id="olivia-campbell",
        region="Oceania",
        name="Olivia Campbell",
        machine_type="Correia de mineração",
        country="Austrália",
        country_code="AUS",
        latitude_deg=-32.5,
        longitude_deg=147.0,
        timezone="Australia/Sydney",
        phone="+61 0 0000 0000",
        email="olivia.campbell@example.com",
    ),
    Customer(
        id="emma-walker",
        region="Oceania",
        name="Emma Walker",
        machine_type="Bomba de ordenha",
        country="Nova Zelândia",
        country_code="NZL",
        latitude_deg=-38.5,
        longitude_deg=176.0,
        timezone="Pacific/Auckland",
        phone="+64 00 000 0000",
        email="emma.walker@example.com",
    ),
    Customer(
        id="mariana-solis",
        region="América Central",
        name="Mariana Solís",
        machine_type="Torrador de café",
        country="Costa Rica",
        country_code="CRI",
        latitude_deg=10.0,
        longitude_deg=-84.2,
        timezone="America/Costa_Rica",
        phone="+506 0000 0000",
        email="mariana.solis@example.com",
    ),
    Customer(
        id="diego-morales",
        region="América Central",
        name="Diego Morales",
        machine_type="Centrífuga de açúcar",
        country="Guatemala",
        country_code="GTM",
        latitude_deg=15.5,
        longitude_deg=-90.3,
        timezone="America/Guatemala",
        phone="+502 0000 0000",
        email="diego.morales@example.com",
    ),
    Customer(
        id="ana-souza",
        region="América Latina",
        name="Ana Souza",
        machine_type="Secador de grãos",
        country="Brasil",
        country_code="BRA",
        latitude_deg=-21.2,
        longitude_deg=-45.0,
        timezone="America/Sao_Paulo",
        phone="+55 00 00000-0000",
        email="ana.souza@example.com",
    ),
    Customer(
        id="camilo-restrepo",
        region="América Latina",
        name="Camilo Restrepo",
        machine_type="Descascador de café",
        country="Colômbia",
        country_code="COL",
        latitude_deg=4.6,
        longitude_deg=-74.1,
        timezone="America/Bogota",
        phone="+57 000 0000000",
        email="camilo.restrepo@example.com",
    ),
    Customer(
        id="lucia-fernandez",
        region="América Latina",
        name="Lucía Fernández",
        machine_type="Moinho de trigo",
        country="Argentina",
        country_code="ARG",
        latitude_deg=-34.0,
        longitude_deg=-60.5,
        timezone="America/Argentina/Buenos_Aires",
        phone="+54 00 0000-0000",
        email="lucia.fernandez@example.com",
    ),
)
