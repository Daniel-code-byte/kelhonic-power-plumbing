"""
Starting location data: every Kenyan county and every Nigerian state plus the
FCT, each with its capital and main towns (approximate centre points).

Towns: (name, latitude, longitude) or (name, latitude, longitude, True) for a
neighbourhood inside a larger town. More towns and estates can be added at any
time from the dashboard (Technician network → Coverage), so any town in either
country can be served.
"""

KENYA = [
    # (code, county, lat, lng, towns)
    ("001", "Mombasa", -4.0435, 39.6682, [("Mombasa", -4.0435, 39.6682), ("Nyali", -4.0226, 39.7147, True), ("Likoni", -4.0897, 39.6587, True),
                                          ("Bamburi", -3.9940, 39.7290, True), ("Changamwe", -4.0270, 39.6280, True), ("Mtwapa", -3.9425, 39.7444)]),
    ("002", "Kwale", -4.1816, 39.4606, [("Kwale", -4.1816, 39.4606), ("Ukunda", -4.2878, 39.5660), ("Diani", -4.3167, 39.5667), ("Msambweni", -4.4667, 39.4833)]),
    ("003", "Kilifi", -3.6305, 39.8499, [("Kilifi", -3.6305, 39.8499), ("Malindi", -3.2192, 40.1169), ("Watamu", -3.3546, 40.0240), ("Mariakani", -3.8627, 39.4733)]),
    ("004", "Tana River", -1.4999, 40.0300, [("Hola", -1.4999, 40.0300), ("Garsen", -2.2700, 40.1170), ("Bura", -1.1000, 39.9500)]),
    ("005", "Lamu", -2.2717, 40.9020, [("Lamu", -2.2717, 40.9020), ("Mpeketoni", -2.3900, 40.6950), ("Mokowe", -2.2333, 40.8500)]),
    ("006", "Taita-Taveta", -3.3961, 38.5561, [("Mwatate", -3.5050, 38.3780), ("Voi", -3.3961, 38.5561), ("Wundanyi", -3.4019, 38.3640), ("Taveta", -3.3983, 37.6750)]),
    ("007", "Garissa", -0.4532, 39.6461, [("Garissa", -0.4532, 39.6461), ("Dadaab", 0.0570, 40.3090)]),
    ("008", "Wajir", 1.7471, 40.0573, [("Wajir", 1.7471, 40.0573), ("Habaswein", 1.0100, 39.4900)]),
    ("009", "Mandera", 3.9366, 41.8670, [("Mandera", 3.9366, 41.8670), ("El Wak", 2.8000, 40.9300)]),
    ("010", "Marsabit", 2.3284, 37.9899, [("Marsabit", 2.3284, 37.9899), ("Moyale", 3.5167, 39.0500), ("Laisamis", 1.6000, 37.8000)]),
    ("011", "Isiolo", 0.3546, 37.5822, [("Isiolo", 0.3546, 37.5822), ("Merti", 1.0667, 38.6667)]),
    ("012", "Meru", 0.0470, 37.6498, [("Meru", 0.0470, 37.6498), ("Maua", 0.2333, 37.9333), ("Timau", 0.0833, 37.2333), ("Nkubu", -0.0667, 37.6667)]),
    ("013", "Tharaka-Nithi", -0.3333, 37.6500, [("Chuka", -0.3333, 37.6500), ("Kathwana", -0.2000, 37.8800), ("Marimanti", -0.1500, 37.9800)]),
    ("014", "Embu", -0.5389, 37.4596, [("Embu", -0.5389, 37.4596), ("Runyenjes", -0.4167, 37.5667), ("Siakago", -0.5833, 37.6333)]),
    ("015", "Kitui", -1.3667, 38.0106, [("Kitui", -1.3667, 38.0106), ("Mwingi", -0.9333, 38.0667), ("Mutomo", -1.8500, 38.2167)]),
    ("016", "Machakos", -1.5177, 37.2634, [("Machakos", -1.5177, 37.2634), ("Athi River", -1.4560, 36.9780), ("Syokimau", -1.3630, 36.9370, True),
                                           ("Kangundo", -1.3000, 37.3500), ("Tala", -1.2667, 37.3167)]),
    ("017", "Makueni", -1.7833, 37.6333, [("Wote", -1.7833, 37.6333), ("Emali", -2.0833, 37.4667), ("Mtito Andei", -2.6900, 38.1600), ("Kibwezi", -2.4167, 37.9667)]),
    ("018", "Nyandarua", -0.2667, 36.3833, [("Ol Kalou", -0.2667, 36.3833), ("Engineer", -0.6000, 36.6000), ("Njabini", -0.7333, 36.6667)]),
    ("019", "Nyeri", -0.4201, 36.9476, [("Nyeri", -0.4201, 36.9476), ("Karatina", -0.4833, 37.1333), ("Othaya", -0.5500, 36.9333), ("Naro Moru", -0.1667, 37.0167)]),
    ("020", "Kirinyaga", -0.4989, 37.2803, [("Kerugoya", -0.4989, 37.2803), ("Kutus", -0.5667, 37.3167), ("Sagana", -0.6667, 37.2000), ("Wang'uru", -0.6833, 37.3667)]),
    ("021", "Murang'a", -0.7210, 37.1526, [("Murang'a", -0.7210, 37.1526), ("Kenol", -0.9000, 37.1500), ("Kangema", -0.6833, 36.9667), ("Maragua", -0.8000, 37.1333)]),
    ("022", "Kiambu", -1.1714, 36.8356, [("Kiambu", -1.1714, 36.8356), ("Thika", -1.0333, 37.0693), ("Ruiru", -1.1466, 36.9609), ("Juja", -1.1000, 37.0167),
                                         ("Kikuyu", -1.2463, 36.6629), ("Limuru", -1.1136, 36.6420), ("Githunguri", -1.0583, 36.7750), ("Kiambaa", -1.1667, 36.8167)]),
    ("023", "Turkana", 3.1191, 35.5973, [("Lodwar", 3.1191, 35.5973), ("Kakuma", 3.7167, 34.8667), ("Lokichoggio", 4.2000, 34.3500)]),
    ("024", "West Pokot", 1.2389, 35.1119, [("Kapenguria", 1.2389, 35.1119), ("Makutano", 1.2500, 35.1000), ("Chepareria", 1.3000, 35.2000)]),
    ("025", "Samburu", 1.0967, 36.6983, [("Maralal", 1.0967, 36.6983), ("Baragoi", 1.7833, 36.7833), ("Wamba", 0.9833, 37.3167),
                                          ("Archers Post", 0.6500, 37.6667), ("Kisima", 0.9333, 36.8000), ("Suguta Marmar", 1.0333, 36.7000)]),
    ("026", "Trans Nzoia", 1.0157, 35.0062, [("Kitale", 1.0157, 35.0062), ("Endebess", 1.0833, 34.8500), ("Kiminini", 0.9000, 34.9333)]),
    ("027", "Uasin Gishu", 0.5143, 35.2698, [("Eldoret", 0.5143, 35.2698), ("Burnt Forest", 0.3833, 35.4333), ("Turbo", 0.6333, 35.0500), ("Moi's Bridge", 0.8667, 35.1167)]),
    ("028", "Elgeyo-Marakwet", 0.6703, 35.5081, [("Iten", 0.6703, 35.5081), ("Kapsowar", 0.9833, 35.5667), ("Chepkorio", 0.4000, 35.5333)]),
    ("029", "Nandi", 0.2039, 35.1050, [("Kapsabet", 0.2039, 35.1050), ("Nandi Hills", 0.1000, 35.1833), ("Mosoriot", 0.3167, 35.1667)]),
    ("030", "Baringo", 0.4919, 35.7430, [("Kabarnet", 0.4919, 35.7430), ("Eldama Ravine", 0.0500, 35.7167), ("Marigat", 0.4667, 35.9833), ("Mogotio", -0.0167, 35.9667)]),
    ("031", "Laikipia", 0.2728, 36.5383, [("Rumuruti", 0.2728, 36.5383), ("Nanyuki", 0.0167, 37.0667), ("Nyahururu", 0.0333, 36.3667), ("Doldol", 0.4000, 37.1667)]),
    ("032", "Nakuru", -0.3031, 36.0800, [("Nakuru", -0.3031, 36.0800), ("Naivasha", -0.7167, 36.4333), ("Gilgil", -0.4917, 36.3167), ("Molo", -0.2500, 35.7333),
                                         ("Njoro", -0.3333, 35.9500), ("Mai Mahiu", -1.0167, 36.5833)]),
    ("033", "Narok", -1.0806, 35.8711, [("Narok", -1.0806, 35.8711), ("Kilgoris", -1.0000, 34.8833), ("Ololulung'a", -1.0167, 35.6667)]),
    ("034", "Kajiado", -1.8524, 36.7768, [("Kajiado", -1.8524, 36.7768), ("Kitengela", -1.4745, 36.9614), ("Ngong", -1.3527, 36.6699),
                                          ("Ongata Rongai", -1.3963, 36.7442), ("Kiserian", -1.4300, 36.6900), ("Isinya", -1.6667, 36.8500),
                                          ("Namanga", -2.5450, 36.7900), ("Loitokitok", -2.9333, 37.5167)]),
    ("035", "Kericho", -0.3677, 35.2831, [("Kericho", -0.3677, 35.2831), ("Litein", -0.5833, 35.1833), ("Londiani", -0.1667, 35.6000)]),
    ("036", "Bomet", -0.7813, 35.3416, [("Bomet", -0.7813, 35.3416), ("Sotik", -0.6833, 35.1167), ("Mulot", -0.9500, 35.4333)]),
    ("037", "Kakamega", 0.2827, 34.7519, [("Kakamega", 0.2827, 34.7519), ("Mumias", 0.3333, 34.4833), ("Malava", 0.4500, 34.8500), ("Butere", 0.2167, 34.4833)]),
    ("038", "Vihiga", 0.0833, 34.7167, [("Mbale", 0.0833, 34.7167), ("Luanda", 0.3167, 34.0667), ("Chavakali", 0.0500, 34.7333), ("Majengo", 0.0667, 34.7000)]),
    ("039", "Bungoma", 0.5635, 34.5606, [("Bungoma", 0.5635, 34.5606), ("Webuye", 0.6167, 34.7667), ("Kimilili", 0.7833, 34.7167), ("Chwele", 0.7500, 34.6167)]),
    ("040", "Busia", 0.4608, 34.1115, [("Busia", 0.4608, 34.1115), ("Malaba", 0.6333, 34.2833), ("Nambale", 0.4500, 34.2500), ("Port Victoria", 0.1000, 33.9833)]),
    ("041", "Siaya", 0.0607, 34.2881, [("Siaya", 0.0607, 34.2881), ("Bondo", -0.1000, 34.2667), ("Ugunja", 0.1833, 34.3000), ("Yala", 0.1000, 34.5333)]),
    ("042", "Kisumu", -0.0917, 34.7680, [("Kisumu", -0.0917, 34.7680), ("Ahero", -0.1667, 34.9167), ("Maseno", -0.0000, 34.6000), ("Muhoroni", -0.1500, 35.2000),
                                         ("Kondele", -0.0870, 34.7780, True), ("Milimani (Kisumu)", -0.1000, 34.7500, True)]),
    ("043", "Homa Bay", -0.5273, 34.4571, [("Homa Bay", -0.5273, 34.4571), ("Mbita", -0.4333, 34.2000), ("Oyugis", -0.5167, 34.7333), ("Kendu Bay", -0.3667, 34.6500)]),
    ("044", "Migori", -1.0634, 34.4731, [("Migori", -1.0634, 34.4731), ("Rongo", -0.7667, 34.6000), ("Awendo", -0.9000, 34.5333), ("Isebania", -1.2333, 34.4833)]),
    ("045", "Kisii", -0.6817, 34.7667, [("Kisii", -0.6817, 34.7667), ("Ogembo", -0.8000, 34.7167), ("Suneka", -0.6500, 34.7000), ("Keroka", -0.7667, 34.9500)]),
    ("046", "Nyamira", -0.5633, 34.9358, [("Nyamira", -0.5633, 34.9358), ("Nyansiongo", -0.5333, 35.0167), ("Ekerenyo", -0.5000, 34.9500)]),
    ("047", "Nairobi", -1.2864, 36.8172, [
        ("Nairobi CBD", -1.2864, 36.8172), ("Westlands", -1.2676, 36.8108, True), ("Kilimani", -1.2898, 36.7830, True), ("Kileleshwa", -1.2800, 36.7860, True),
        ("Lavington", -1.2790, 36.7700, True), ("Karen", -1.3197, 36.7073, True), ("Langata", -1.3460, 36.7580, True), ("South B", -1.3100, 36.8350, True),
        ("South C", -1.3200, 36.8250, True), ("Industrial Area", -1.3070, 36.8510, True), ("Embakasi", -1.3195, 36.8940, True), ("Utawala", -1.2860, 36.9620, True),
        ("Eastleigh", -1.2740, 36.8510, True), ("Kasarani", -1.2219, 36.8987, True), ("Roysambu", -1.2180, 36.8880, True), ("Kahawa", -1.1840, 36.9230, True),
        ("Ruaka", -1.2050, 36.7790, True), ("Parklands", -1.2610, 36.8180, True), ("Gigiri", -1.2330, 36.8030, True), ("Runda", -1.2170, 36.8100, True),
        ("Donholm", -1.2950, 36.8890, True), ("Buruburu", -1.2860, 36.8770, True), ("Umoja", -1.2830, 36.8970, True), ("Kayole", -1.2760, 36.9130, True),
        ("Dagoretti", -1.2960, 36.7300, True), ("Kawangware", -1.2850, 36.7480, True), ("Upper Hill", -1.2990, 36.8150, True), ("Madaraka", -1.3120, 36.8190, True),
    ]),
]

NIGERIA = [
    # (code, state, lat, lng, towns)
    ("AB", "Abia", 5.5250, 7.4922, [("Umuahia", 5.5250, 7.4922), ("Aba", 5.1066, 7.3667), ("Ohafia", 5.6167, 7.8333), ("Arochukwu", 5.3833, 7.9167)]),
    ("AD", "Adamawa", 9.2035, 12.4954, [("Yola", 9.2035, 12.4954), ("Jimeta", 9.2797, 12.4580), ("Mubi", 10.2676, 13.2644), ("Numan", 9.4667, 12.0333)]),
    ("AK", "Akwa Ibom", 5.0377, 7.9128, [("Uyo", 5.0377, 7.9128), ("Eket", 4.6423, 7.9244), ("Ikot Ekpene", 5.1833, 7.7167), ("Oron", 4.8167, 8.2333)]),
    ("AN", "Anambra", 6.2105, 7.0741, [("Awka", 6.2105, 7.0741), ("Onitsha", 6.1450, 6.7850), ("Nnewi", 6.0167, 6.9167), ("Ekwulobia", 6.0333, 7.0833)]),
    ("BA", "Bauchi", 10.3158, 9.8442, [("Bauchi", 10.3158, 9.8442), ("Azare", 11.6765, 10.1948), ("Misau", 11.3167, 10.4667)]),
    ("BY", "Bayelsa", 4.9267, 6.2676, [("Yenagoa", 4.9267, 6.2676), ("Brass", 4.3150, 6.2420), ("Ogbia", 4.6833, 6.3167)]),
    ("BE", "Benue", 7.7322, 8.5391, [("Makurdi", 7.7322, 8.5391), ("Gboko", 7.3167, 9.0000), ("Otukpo", 7.1904, 8.1300)]),
    ("BO", "Borno", 11.8311, 13.1510, [("Maiduguri", 11.8311, 13.1510), ("Biu", 10.6111, 12.1950), ("Bama", 11.5221, 13.6856)]),
    ("CR", "Cross River", 4.9757, 8.3417, [("Calabar", 4.9757, 8.3417), ("Ikom", 5.9667, 8.7167), ("Ogoja", 6.6583, 8.7992), ("Ugep", 5.8000, 8.0833)]),
    ("DE", "Delta", 6.1980, 6.7300, [("Asaba", 6.1980, 6.7300), ("Warri", 5.5167, 5.7500), ("Sapele", 5.8941, 5.6767), ("Ughelli", 5.5000, 5.9833), ("Agbor", 6.2500, 6.2000)]),
    ("EB", "Ebonyi", 6.3249, 8.1137, [("Abakaliki", 6.3249, 8.1137), ("Afikpo", 5.8920, 7.9350), ("Onueke", 6.1500, 8.0333)]),
    ("ED", "Edo", 6.3350, 5.6037, [("Benin City", 6.3350, 5.6037), ("Auchi", 7.0667, 6.2667), ("Ekpoma", 6.7500, 6.1333), ("Uromi", 6.7000, 6.3333)]),
    ("EK", "Ekiti", 7.6211, 5.2214, [("Ado-Ekiti", 7.6211, 5.2214), ("Ikere-Ekiti", 7.5000, 5.2333), ("Ikole", 7.7833, 5.5167)]),
    ("EN", "Enugu", 6.4584, 7.5464, [("Enugu", 6.4584, 7.5464), ("Nsukka", 6.8567, 7.3958), ("Agbani", 6.3000, 7.5500), ("Oji River", 6.2667, 7.2667)]),
    ("FC", "Federal Capital Territory", 9.0579, 7.4951, [
        ("Abuja Central (Garki)", 9.0300, 7.4900), ("Wuse", 9.0765, 7.4686, True), ("Maitama", 9.0882, 7.4934, True), ("Asokoro", 9.0400, 7.5300, True),
        ("Gwarinpa", 9.1100, 7.4000, True), ("Jabi", 9.0700, 7.4250, True), ("Lugbe", 8.9800, 7.3600, True), ("Kubwa", 9.1550, 7.3220),
        ("Lokogoma", 8.9800, 7.4600, True), ("Gwagwalada", 8.9428, 7.0767), ("Bwari", 9.2833, 7.3833), ("Kuje", 8.8794, 7.2276),
    ]),
    ("GO", "Gombe", 10.2897, 11.1673, [("Gombe", 10.2897, 11.1673), ("Kumo", 10.0458, 11.2135), ("Billiri", 9.8650, 11.2249)]),
    ("IM", "Imo", 5.4836, 7.0333, [("Owerri", 5.4836, 7.0333), ("Orlu", 5.7957, 7.0351), ("Okigwe", 5.8292, 7.3500)]),
    ("JI", "Jigawa", 11.7560, 9.3389, [("Dutse", 11.7560, 9.3389), ("Hadejia", 12.4498, 10.0444), ("Kazaure", 12.6522, 8.4125)]),
    ("KD", "Kaduna", 10.5222, 7.4383, [("Kaduna", 10.5222, 7.4383), ("Zaria", 11.0855, 7.7199), ("Kafanchan", 9.5833, 8.3000)]),
    ("KN", "Kano", 12.0022, 8.5920, [("Kano", 12.0022, 8.5920), ("Wudil", 11.8097, 8.8431), ("Bichi", 12.2333, 8.2333), ("Nassarawa (Kano)", 12.0000, 8.5333, True)]),
    ("KT", "Katsina", 12.9908, 7.6018, [("Katsina", 12.9908, 7.6018), ("Funtua", 11.5233, 7.3081), ("Daura", 13.0333, 8.3167)]),
    ("KE", "Kebbi", 12.4539, 4.1975, [("Birnin Kebbi", 12.4539, 4.1975), ("Argungu", 12.7448, 4.5251), ("Yauri", 10.8333, 4.7667)]),
    ("KO", "Kogi", 7.8023, 6.7333, [("Lokoja", 7.8023, 6.7333), ("Okene", 7.5500, 6.2333), ("Idah", 7.1000, 6.7333), ("Anyigba", 7.4833, 7.1667)]),
    ("KW", "Kwara", 8.4966, 4.5421, [("Ilorin", 8.4966, 4.5421), ("Offa", 8.1500, 4.7167), ("Omu-Aran", 8.1333, 5.1000)]),
    ("LA", "Lagos", 6.6018, 3.3515, [
        ("Ikeja", 6.6018, 3.3515), ("Lekki", 6.4698, 3.5852), ("Victoria Island", 6.4281, 3.4219, True), ("Ikoyi", 6.4550, 3.4350, True),
        ("Surulere", 6.5000, 3.3500, True), ("Yaba", 6.5095, 3.3711, True), ("Ikorodu", 6.6194, 3.5105), ("Ajah", 6.4667, 3.5667, True),
        ("Festac", 6.4667, 3.2833, True), ("Gbagada", 6.5500, 3.3833, True), ("Maryland", 6.5700, 3.3650, True), ("Magodo", 6.6200, 3.3850, True),
        ("Ogba", 6.6250, 3.3400, True), ("Agege", 6.6250, 3.3167), ("Epe", 6.5833, 3.9833), ("Badagry", 6.4167, 2.8833), ("Apapa", 6.4489, 3.3592, True),
        ("Ojo", 6.4667, 3.1833), ("Alimosho", 6.6100, 3.2958),
    ]),
    ("NA", "Nasarawa", 8.4939, 8.5150, [("Lafia", 8.4939, 8.5150), ("Keffi", 8.8486, 7.8736), ("Karu", 9.0000, 7.6833), ("Akwanga", 8.9167, 8.4000)]),
    ("NI", "Niger", 9.6139, 6.5569, [("Minna", 9.6139, 6.5569), ("Bida", 9.0833, 6.0167), ("Suleja", 9.1806, 7.1794), ("Kontagora", 10.4000, 5.4667)]),
    ("OG", "Ogun", 7.1475, 3.3619, [("Abeokuta", 7.1475, 3.3619), ("Ijebu-Ode", 6.8194, 3.9173), ("Sagamu", 6.8333, 3.6500), ("Ota", 6.6833, 3.2333), ("Mowe", 6.8167, 3.4333)]),
    ("ON", "Ondo", 7.2571, 5.2058, [("Akure", 7.2571, 5.2058), ("Ondo", 7.1000, 4.8333), ("Owo", 7.1962, 5.5868), ("Ore", 6.7500, 4.8833)]),
    ("OS", "Osun", 7.7827, 4.5418, [("Osogbo", 7.7827, 4.5418), ("Ile-Ife", 7.4667, 4.5667), ("Ilesa", 7.6167, 4.7333), ("Ede", 7.7333, 4.4333)]),
    ("OY", "Oyo", 7.3775, 3.9470, [("Ibadan", 7.3775, 3.9470), ("Ogbomosho", 8.1333, 4.2500), ("Oyo", 7.8500, 3.9333), ("Iseyin", 7.9667, 3.6000)]),
    ("PL", "Plateau", 9.8965, 8.8583, [("Jos", 9.8965, 8.8583), ("Bukuru", 9.8000, 8.8667), ("Pankshin", 9.3333, 9.4333), ("Shendam", 8.8833, 9.5333)]),
    ("RI", "Rivers", 4.8156, 7.0498, [("Port Harcourt", 4.8156, 7.0498), ("Obio-Akpor", 4.8500, 7.0000), ("Bonny", 4.4500, 7.1667), ("Eleme", 4.7833, 7.1167),
                                      ("GRA Port Harcourt", 4.8240, 7.0170, True), ("Trans-Amadi", 4.8100, 7.0400, True)]),
    ("SO", "Sokoto", 13.0059, 5.2476, [("Sokoto", 13.0059, 5.2476), ("Tambuwal", 12.4000, 4.6500), ("Wurno", 13.2900, 5.4240)]),
    ("TA", "Taraba", 8.8937, 11.3596, [("Jalingo", 8.8937, 11.3596), ("Wukari", 7.8714, 9.7780), ("Takum", 7.2667, 9.9833)]),
    ("YO", "Yobe", 11.7470, 11.9608, [("Damaturu", 11.7470, 11.9608), ("Potiskum", 11.7128, 11.0780), ("Gashua", 12.8681, 11.0464)]),
    ("ZA", "Zamfara", 12.1704, 6.6641, [("Gusau", 12.1704, 6.6641), ("Kaura Namoda", 12.5939, 6.5868), ("Talata Mafara", 12.5667, 6.0667)]),
]


def load(apps=None):
    """Create any missing regions and towns. Safe to run repeatedly; never changes or removes owner edits."""
    if apps is None:
        from django.apps import apps as django_apps
        apps = django_apps
    Country = apps.get_model("core", "CountryConfiguration")
    Region = apps.get_model("network", "Region")
    Town = apps.get_model("network", "Town")
    made = 0
    for code, data, kind in (("KE", KENYA, "county"), ("NG", NIGERIA, "state")):
        country = Country.objects.filter(code=code).first()
        if not country:
            continue
        for rcode, name, lat, lng, towns in data:
            k = "territory" if rcode == "FC" else kind
            region, _ = Region.objects.get_or_create(country=country, name=name,
                                                     defaults={"code": rcode, "kind": k, "latitude": lat, "longitude": lng})
            for t in towns:
                tname, tlat, tlng = t[0], t[1], t[2]
                _, created = Town.objects.get_or_create(region=region, name=tname, defaults={
                    "latitude": tlat, "longitude": tlng, "is_neighbourhood": len(t) > 3 and t[3]})
                made += created
    return made
