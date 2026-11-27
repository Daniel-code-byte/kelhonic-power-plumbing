"""
Safety guidance used by the chat assistant, in English and Kiswahili.

Each topic has the words that bring it up, a short title and the advice.
Emergency topics are checked before anything else, even in the middle of a
form, because someone may be in danger.

Text format: **bold**, new lines, and lines starting with "- " for bullets.
Have a qualified person review any change to this advice.
"""

EMERGENCY_NUMBERS = {
    "en": "Emergency numbers: **Kenya 999 or 112**, **Nigeria 112**.",
    "sw": "Nambari za dharura: **Kenya 999 au 112**, **Nigeria 112**.",
}

# key: (emergency?, title_en, title_sw, keywords, text_en, text_sw)
TOPICS = {
    "shock": (
        True,
        "Electric shock", "Kushtukwa na umeme",
        ["electric shock", "shocked", "got shocked", "electrocuted", "electrocution", "electrocute",
         "umeme umenishika", "umeme umemshika", "kushtuka umeme", "amepigwa na umeme", "nimepigwa na umeme", "shoti ya umeme"],
        "**If someone has had an electric shock:**\n"
        "- Do **not** touch them while they may still be touching the power source.\n"
        "- Switch off the power at the main switch or breaker, or unplug the appliance.\n"
        "- If you cannot switch it off, push the source away with something dry that does not conduct, like a wooden broom handle. Stand on something dry.\n"
        "- Call for emergency help now.\n"
        "- Once it is safe, check breathing. If they are not breathing and you are trained, start CPR.\n"
        "- Cool burns with clean running water. Anyone who had a shock should see a doctor, even if they feel fine.",
        "**Kama mtu ameshtukwa na umeme:**\n"
        "- **Usimguse** wakati bado anaweza kuwa anagusa chanzo cha umeme.\n"
        "- Zima umeme kwenye swichi kuu au breaker, au chomoa kifaa.\n"
        "- Kama huwezi kuzima, sukuma chanzo mbali kwa kitu kikavu kisichopitisha umeme, kama mpini wa ufagio wa mbao. Simama juu ya kitu kikavu.\n"
        "- Piga simu ya dharura sasa hivi.\n"
        "- Ikishakuwa salama, angalia kama anapumua. Kama hapumui na umefunzwa, anza CPR.\n"
        "- Poza majeraha ya moto kwa maji safi yanayotiririka. Aliyeshtukwa na umeme aonane na daktari hata kama anajisikia vizuri.",
    ),
    "fire": (
        True,
        "Electrical fire or smoke", "Moto au moshi wa umeme",
        ["electrical fire", "fire", "on fire", "smoke", "smoking", "flames",
         "moto", "moshi", "inaungua", "imeshika moto", "kuungua"],
        "**Electrical fire or smoke:**\n"
        "- Get everyone out and call for emergency help.\n"
        "- If you can reach it safely, switch off the power at the main switch.\n"
        "- **Never use water** on an electrical fire. Only use a CO2 or dry powder extinguisher, and only if the fire is small and you have a clear way out.\n"
        "- Do not go back inside until the fire service says it is safe.",
        "**Moto au moshi wa umeme:**\n"
        "- Toa kila mtu nje na piga simu ya dharura.\n"
        "- Kama unaweza kufikia swichi kuu kwa usalama, zima umeme.\n"
        "- **Usitumie maji kamwe** kwenye moto wa umeme. Tumia kizima moto cha CO2 au cha unga (dry powder) tu, na kama moto ni mdogo na una njia ya kutoka.\n"
        "- Usirudi ndani hadi wazima moto waseme ni salama.",
    ),
    "sparks": (
        True,
        "Sparks or burning smell", "Cheche au harufu ya kuungua",
        ["sparks", "sparking", "spark", "burning smell", "smells burning", "smell of burning", "smells of burning",
         "burning", "smells like burning", "socket is hot", "hot socket",
         "melting", "melted socket", "buzzing socket", "cheche", "harufu ya kuungua", "soketi ina joto", "soketi inaungua"],
        "**Sparks, a burning smell, or a hot or melted socket:**\n"
        "- Stop using it. Switch off at the breaker or main switch, then unplug if it is safe.\n"
        "- Do not touch a socket or switch that is hot, cracked or melted.\n"
        "- Keep it switched off until a qualified electrician has checked it.\n"
        "- If you see smoke or flames, leave and call for emergency help.",
        "**Cheche, harufu ya kuungua, au soketi yenye joto au iliyoyeyuka:**\n"
        "- Acha kuitumia. Zima kwenye breaker au swichi kuu, kisha chomoa kama ni salama.\n"
        "- Usiguse soketi au swichi yenye joto, iliyopasuka au iliyoyeyuka.\n"
        "- Iache imezimwa hadi fundi umeme aliyehitimu aikague.\n"
        "- Ukiona moshi au moto, toka nje na piga simu ya dharura.",
    ),
    "power_line": (
        True,
        "Fallen power line", "Waya wa umeme ulioanguka",
        ["power line", "fallen wire", "fallen line", "live wire", "wire on the ground", "cable on the ground", "pole fell",
         "waya umeanguka", "nguzo imeanguka", "waya chini"],
        "**Fallen or low power line:**\n"
        "- Treat it as live. Stay at least **10 metres** away and keep others and animals away.\n"
        "- Do not touch anything it is touching: fences, water, cars or trees.\n"
        "- If a line falls on your car, stay inside unless there is a fire.\n"
        "- Report it to your power company's emergency line straight away.\n"
        "Kelhonic does not work on utility lines. That is the power company's job.",
        "**Waya wa umeme ulioanguka au ulio chini:**\n"
        "- Chukulia kuwa una umeme. Kaa angalau **mita 10** mbali na zuia watu na wanyama wasikaribie.\n"
        "- Usiguse kitu chochote unachogusa: uzio, maji, magari au miti.\n"
        "- Waya ukiangukia gari lako, baki ndani isipokuwa kuna moto.\n"
        "- Ripoti mara moja kwa nambari ya dharura ya kampuni ya umeme.\n"
        "Kelhonic haifanyi kazi kwenye nyaya za kampuni ya umeme.",
    ),
    "gas": (
        True,
        "Gas leak", "Gesi inavuja",
        ["gas leak", "smell gas", "gas smell", "smell of gas", "leaking gas", "lpg", "cooking gas",
         "gesi inavuja", "harufu ya gesi", "gesi ya kupikia"],
        "**If you smell gas:**\n"
        "- Do not switch lights or appliances on or off, and do not light anything.\n"
        "- Turn off the gas cylinder valve if you can do it safely.\n"
        "- Open doors and windows, then get everyone outside.\n"
        "- Call your gas supplier or emergency services from outside.\n"
        "Kelhonic does not repair gas systems.",
        "**Ukisikia harufu ya gesi:**\n"
        "- Usiwashe wala kuzima taa au vifaa vya umeme, na usiwashe moto wowote.\n"
        "- Funga valvu ya mtungi wa gesi kama unaweza kwa usalama.\n"
        "- Fungua milango na madirisha, kisha toa kila mtu nje.\n"
        "- Piga simu kwa msambazaji wa gesi au huduma za dharura ukiwa nje.\n"
        "Kelhonic haitengenezi mifumo ya gesi.",
    ),
    "flood": (
        True,
        "Burst pipe or flooding", "Bomba limepasuka au mafuriko",
        ["burst pipe", "pipe burst", "flooding", "flooded", "flood", "water everywhere", "water leaking into socket",
         "water near socket", "bomba limepasuka", "mafuriko", "maji kila mahali", "maji yamejaa", "maji kwenye soketi"],
        "**Burst pipe or flooding:**\n"
        "- Close the main water valve (stopcock) to stop the water.\n"
        "- If water is near sockets, wiring or appliances, switch off the electricity at the main switch, but **only if you can reach it while standing somewhere dry**. If not, keep away and call an electrician.\n"
        "- Do not touch electrical items while you are wet or standing in water.\n"
        "- Move valuables away from the water, then call a plumber.",
        "**Bomba limepasuka au mafuriko:**\n"
        "- Funga valvu kuu ya maji ili kusimamisha maji.\n"
        "- Kama maji yako karibu na soketi, nyaya au vifaa, zima umeme kwenye swichi kuu, **lakini tu kama unaweza kuifikia ukiwa umesimama mahali pakavu**. Kama sivyo, kaa mbali na umwite fundi umeme.\n"
        "- Usiguse vifaa vya umeme ukiwa umelowa au umesimama kwenye maji.\n"
        "- Ondoa vitu vya thamani kwenye maji, kisha mwite fundi bomba.",
    ),
    "sewage": (
        False,
        "Sewage or blocked drain", "Maji taka au mfereji ulioziba",
        ["sewage", "sewer", "blocked drain", "drain blocked", "drain is blocked", "overflowing toilet", "toilet overflowing",
         "sewage smell", "bad smell drain",
         "maji taka", "choo kimeziba", "mfereji umeziba", "shimo la maji taka"],
        "**Sewage backing up or a blocked drain:**\n"
        "- Stop using taps, toilets and showers that drain into it.\n"
        "- Keep children and pets away. Sewage carries germs, so avoid touching it and wear gloves and boots if you must.\n"
        "- Open windows to air the room. Never go into a septic tank or manhole, because the gases can kill.\n"
        "- Ask us to clear it. Our drainage team can unblock lines and fix the cause.",
        "**Maji taka yanarudi au mfereji umeziba:**\n"
        "- Acha kutumia mabomba, vyoo na bafu zinazomwaga humo.\n"
        "- Zuia watoto na wanyama. Maji taka yana vijidudu, kwa hivyo usiyaguse; vaa glavu na buti ukilazimika.\n"
        "- Fungua madirisha. Usiingie kamwe kwenye tanki la maji taka au shimo, kwa sababu gesi zake zinaweza kuua.\n"
        "- Tuombe tuuzibue. Timu yetu ya mifereji inaweza kufungua na kurekebisha chanzo.",
    ),
    "generator": (
        False,
        "Generator safety", "Usalama wa jenereta",
        ["generator", "genset", "carbon monoxide", "fumes", "backfeed", "back feed", "jenereta", "moshi wa jenereta"],
        "**Generator safety:**\n"
        "- **Never run a generator indoors**, in a garage or near windows and doors. Its exhaust has carbon monoxide, which you cannot see or smell and which can kill.\n"
        "- Never plug a generator into a wall socket to power the house. This back-feeds the lines and can kill you or utility workers. Have an electrician fit a proper changeover switch.\n"
        "- Switch it off and let it cool before refuelling, and store fuel away from the house.\n"
        "- If anyone feels dizzy, has a headache or feels sick near a generator, get them into fresh air and get medical help.",
        "**Usalama wa jenereta:**\n"
        "- **Usiwashe jenereta ndani ya nyumba kamwe**, wala kwenye gereji au karibu na madirisha na milango. Moshi wake una carbon monoxide, isiyoonekana wala kunusika, na inaweza kuua.\n"
        "- Usichomeke jenereta kwenye soketi ya ukuta kuwasha nyumba. Hii inarudisha umeme kwenye nyaya na inaweza kukuua wewe au wafanyakazi wa umeme. Mwombe fundi akuwekee changeover switch.\n"
        "- Zima na iache ipoe kabla ya kuongeza mafuta, na hifadhi mafuta mbali na nyumba.\n"
        "- Mtu akihisi kizunguzungu, maumivu ya kichwa au kichefuchefu karibu na jenereta, mpeleke kwenye hewa safi na utafute msaada wa matibabu.",
    ),
    "solar": (
        False,
        "Solar and battery safety", "Usalama wa sola na betri",
        ["solar", "solar panel", "inverter", "battery", "batteries", "sola", "paneli", "betri", "inverta"],
        "**Solar and battery safety:**\n"
        "- Solar panels make electricity whenever there is light, even when the grid is off. Never open the inverter, combiner box or battery connections yourself.\n"
        "- Keep batteries in a dry, ventilated place away from children, heat and anything that can burn.\n"
        "- Clean panels from the ground with a soft brush and water where you can. Do not climb onto a wet or steep roof.\n"
        "- If you see a swollen battery, smell burning or see error lights, switch the system off and call us.",
        "**Usalama wa sola na betri:**\n"
        "- Paneli za sola huzalisha umeme kila kuna mwanga, hata umeme wa gridi ukiwa umekatika. Usifungue inverta, combiner box au viunganishi vya betri mwenyewe.\n"
        "- Weka betri mahali pakavu penye hewa, mbali na watoto, joto na vitu vinavyoweza kuungua.\n"
        "- Safisha paneli ukiwa chini kwa brashi laini na maji inapowezekana. Usipande paa lililolowa au lenye mwinuko.\n"
        "- Ukiona betri iliyovimba, harufu ya kuungua au taa za hitilafu, zima mfumo na utupigie.",
    ),
    "tripping": (
        False,
        "Breaker keeps tripping", "Breaker inajizima mara kwa mara",
        ["tripping", "trips", "keeps tripping", "breaker", "circuit breaker", "fuse", "rcd", "elcb", "power keeps going off",
         "breaker inajizima", "fyuzi", "umeme unakatika", "inajizima"],
        "**A breaker or fuse that keeps tripping is a warning, not a nuisance.**\n"
        "- Do not hold it on, tape it, or fit a bigger breaker or fuse.\n"
        "- Unplug everything on that circuit and reset it once. Then plug things back in one at a time to find the faulty one.\n"
        "- If it trips with nothing plugged in, or keeps tripping, there is a wiring or earth fault. Leave it off and call an electrician.\n"
        "- Press the TEST button on your RCD/ELCB once a month. It should switch off straight away.",
        "**Breaker au fyuzi inayojizima mara kwa mara ni onyo.**\n"
        "- Usiishikilie, usiifunge kwa tepu, wala usiweke breaker au fyuzi kubwa zaidi.\n"
        "- Chomoa kila kitu kwenye saketi hiyo na uiwashe mara moja. Kisha chomeka vitu kimoja kimoja kupata kilicho na hitilafu.\n"
        "- Ikijizima bila kitu kilichochomekwa, au ikiendelea kujizima, kuna hitilafu ya nyaya au earth. Iache imezimwa na umwite fundi umeme.\n"
        "- Bonyeza kitufe cha TEST kwenye RCD/ELCB mara moja kwa mwezi. Inapaswa kuzima papo hapo.",
    ),
    "overload": (
        False,
        "Extension cables and overloading", "Extension na kuzidisha mzigo",
        ["extension", "extension cable", "adapter", "adaptor", "overload", "overloaded", "multi plug", "multiplug",
         "too many plugs", "socket extension", "extension ya umeme", "adapta", "soketi nyingi"],
        "**Avoid overloading sockets:**\n"
        "- Plug heavy appliances like irons, kettles, heaters, cookers and water dispensers straight into a wall socket, one per socket.\n"
        "- Never plug one extension into another.\n"
        "- Use certified extensions with a fuse or surge protection, and uncoil cable reels fully.\n"
        "- If a plug, socket or cable feels warm, stop using it.",
        "**Epuka kuzidisha mzigo kwenye soketi:**\n"
        "- Chomeka vifaa vizito kama pasi, birika, hita, jiko na dispenser moja kwa moja kwenye soketi ya ukuta, kimoja kwa kila soketi.\n"
        "- Usichomeke extension moja ndani ya nyingine.\n"
        "- Tumia extension zilizoidhinishwa zenye fyuzi au kinga ya surge, na fungua kabisa nyaya zilizozungushwa.\n"
        "- Plagi, soketi au waya ikihisi joto, acha kuitumia.",
    ),
    "water_electric": (
        False,
        "Water and electricity", "Maji na umeme",
        ["wet hands", "bathroom socket", "electric shower", "instant shower", "water heater", "geyser", "boiler",
         "shower ya umeme", "hita ya maji", "mikono iliyolowa"],
        "**Water and electricity:**\n"
        "- Never touch switches, plugs or appliances with wet hands or while standing on a wet floor.\n"
        "- Electric showers and water heaters must be properly earthed and protected by an RCD. If a shower gives a tingle, stop using it and call us.\n"
        "- Keep sockets away from sinks, baths and outdoor taps unless they are proper weatherproof units.\n"
        "- If a water heater leaks, bangs or keeps tripping, switch it off at its isolator and book a check.",
        "**Maji na umeme:**\n"
        "- Usiguse swichi, plagi au vifaa kwa mikono iliyolowa au ukiwa umesimama kwenye sakafu iliyolowa.\n"
        "- Shower za umeme na hita za maji lazima ziwe na earth na kinga ya RCD. Shower ikikushtua kidogo, acha kuitumia na utupigie.\n"
        "- Weka soketi mbali na sinki, bafu na mabomba ya nje isipokuwa ni za kuzuia maji.\n"
        "- Hita ya maji ikivuja, ikigonga au ikijizima mara kwa mara, izime kwenye swichi yake na uombe ikaguliwe.",
    ),
    "children": (
        False,
        "Child safety at home", "Usalama wa watoto nyumbani",
        ["child", "children", "kids", "baby", "toddler", "child safety", "mtoto", "watoto"],
        "**Keeping children safe:**\n"
        "- Fit socket covers or use shuttered sockets.\n"
        "- Keep cables, chargers and extensions out of reach, and unplug irons and heaters after use.\n"
        "- Keep children away from generators, solar batteries, open drains, manholes and water tanks.\n"
        "- Set water heaters to a safe temperature to avoid scalds.",
        "**Kuwalinda watoto:**\n"
        "- Weka vifuniko vya soketi au tumia soketi zenye kinga.\n"
        "- Weka nyaya, chaja na extension mbali na watoto, na chomoa pasi na hita baada ya kutumia.\n"
        "- Zuia watoto wasikaribie jenereta, betri za sola, mifereji wazi, mashimo na matanki ya maji.\n"
        "- Weka joto la hita ya maji kwa kiwango salama ili kuzuia kuungua.",
    ),
    "storm": (
        False,
        "Storms, lightning and power surges", "Radi, dhoruba na mawimbi ya umeme",
        ["lightning", "storm", "thunder", "surge", "power surge", "power came back", "blackout", "radi", "dhoruba", "umeme ukirudi"],
        "**Storms, lightning and surges:**\n"
        "- Unplug TVs, computers and other electronics during storms or before a planned outage.\n"
        "- Surge protectors help; we can also fit surge protection at your distribution board.\n"
        "- When power comes back after a blackout, wait a few minutes before switching big appliances on.\n"
        "- A lightning protection and earthing system protects tall or exposed buildings. Ask us for an assessment.",
        "**Dhoruba, radi na mawimbi ya umeme:**\n"
        "- Chomoa TV, kompyuta na vifaa vingine vya kielektroniki wakati wa dhoruba au kabla ya umeme kukatwa.\n"
        "- Vifaa vya kuzuia surge husaidia; tunaweza pia kuweka kinga ya surge kwenye distribution board.\n"
        "- Umeme ukirudi baada ya kukatika, subiri dakika chache kabla ya kuwasha vifaa vikubwa.\n"
        "- Mfumo wa kinga ya radi na earthing hulinda majengo marefu au yaliyo wazi. Tuombe tufanye tathmini.",
    ),
    "hiring": (
        False,
        "Staying safe when hiring a technician", "Usalama unapomwajiri fundi",
        ["is it safe", "trust", "identity", "id card", "fake technician", "real technician", "verify technician",
         "fundi bandia", "kitambulisho", "kumwamini fundi"],
        "**Staying safe when a technician visits:**\n"
        "- Kelhonic technicians are our own employees. Check their profile on Find a Technician and ask to see their Kelhonic ID.\n"
        "- **Pay only Kelhonic**, through the invoice link or the account details on your invoice. Never pay a technician personally.\n"
        "- Every payment gets an official receipt you can check on our Verify page.\n"
        "- If anyone asks you to pay them directly, report it to us.",
        "**Usalama fundi anapokutembelea:**\n"
        "- Mafundi wa Kelhonic ni wafanyakazi wetu. Angalia wasifu wao kwenye Tafuta Fundi na uombe kuona kitambulisho chao cha Kelhonic.\n"
        "- **Lipa Kelhonic pekee**, kupitia kiungo cha ankara au maelezo ya akaunti kwenye ankara yako. Usimlipe fundi binafsi kamwe.\n"
        "- Kila malipo hupata risiti rasmi unayoweza kuthibitisha kwenye ukurasa wetu wa Thibitisha.\n"
        "- Mtu yeyote akikuomba umlipe moja kwa moja, turipotie.",
    ),
}

SAFETY_MENU = ["shock", "sparks", "tripping", "overload", "flood", "generator", "solar", "water_electric", "children", "hiring"]
