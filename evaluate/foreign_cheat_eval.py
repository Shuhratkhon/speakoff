"""Anti-cheat calibration for Spanish, German and Japanese (2026-11-29), like evaluate/ko_cheat_eval.py:
  * perplexity of real spoken answers (the analysed samples) vs polished AI-written answers (what a cheater reads out)
  * speed + fillers of real speakers: how many real answers would look "too smooth" at a given limit

Usage: python evaluate/foreign_cheat_eval.py es de ja
"""
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

AI = {
    "es": [
        "En mi tiempo libre, disfruto mucho de la lectura. Leer me permite aprender cosas nuevas y, al mismo tiempo, reducir el estrés del día a día. Además, me gusta especialmente la novela, porque puedo vivir otras vidas a través de los personajes. Por eso, intento leer al menos un libro al mes.",
        "Mi ciudad natal es Valencia, una ciudad situada en la costa mediterránea de España. Es famosa por su paella, sus playas y la Ciudad de las Artes y las Ciencias. Además, cada marzo se celebran las Fallas, una fiesta muy popular. Sin duda, recomiendo visitarla a cualquier persona.",
        "Considero que las redes sociales tienen ventajas y desventajas. Por un lado, nos permiten comunicarnos con personas de todo el mundo y acceder a información rápidamente. Por otro lado, su uso excesivo puede provocar adicción y problemas de privacidad. Por lo tanto, es importante utilizarlas de manera responsable.",
        "La experiencia de la que me siento más orgulloso es haber aprobado el examen DELE. Al principio, la gramática me parecía muy difícil y pensé en rendirme. Sin embargo, estudié todos los días con constancia y, finalmente, obtuve el resultado que deseaba. Esta experiencia me enseñó el valor del esfuerzo.",
        "Para mantenerme saludable, intento hacer ejercicio con regularidad y seguir una dieta equilibrada. Voy al gimnasio tres veces por semana y, además, salgo a caminar todos los días. También procuro dormir lo suficiente y controlar el estrés, ya que la salud mental es igual de importante.",
    ],
    "de": [
        "In meiner Freizeit lese ich sehr gerne. Durch das Lesen kann ich nicht nur neues Wissen erwerben, sondern auch Stress abbauen. Besonders gerne lese ich Romane, weil ich dadurch das Leben verschiedener Menschen kennenlernen kann. Deshalb versuche ich, jeden Monat mindestens ein Buch zu lesen.",
        "Meine Heimatstadt ist Heidelberg, eine schöne Stadt im Südwesten Deutschlands. Sie ist bekannt für ihr historisches Schloss, die Altstadt und die älteste Universität des Landes. Außerdem liegt sie direkt am Neckar, was sie besonders malerisch macht. Ich kann jedem empfehlen, sie einmal zu besuchen.",
        "Meiner Meinung nach haben soziale Medien sowohl Vorteile als auch Nachteile. Einerseits ermöglichen sie es uns, mit Menschen auf der ganzen Welt in Kontakt zu bleiben und schnell Informationen zu erhalten. Andererseits kann eine übermäßige Nutzung zu Sucht und Datenschutzproblemen führen. Daher ist ein verantwortungsvoller Umgang wichtig.",
        "Die Erfahrung, auf die ich am meisten stolz bin, ist das Bestehen der Goethe-Prüfung. Am Anfang fand ich die Grammatik sehr schwierig und wollte fast aufgeben. Trotzdem habe ich jeden Tag konsequent gelernt und schließlich mein Ziel erreicht. Diese Erfahrung hat mir gezeigt, wie wichtig Ausdauer ist.",
        "Um gesund zu bleiben, treibe ich regelmäßig Sport und achte auf eine ausgewogene Ernährung. Ich gehe dreimal pro Woche ins Fitnessstudio und mache außerdem jeden Tag einen Spaziergang. Darüber hinaus versuche ich, ausreichend zu schlafen und Stress zu vermeiden, denn auch die psychische Gesundheit ist wichtig.",
    ],
    "ja": [
        "私は暇な時間に読書をすることが好きです。本を読むことで新しい知識を得られるだけでなく、ストレスを解消することもできます。特に小説を読むのが好きで、登場人物の人生を通してさまざまな経験をすることができます。そのため、毎月少なくとも一冊は本を読むようにしています。",
        "私の故郷は京都です。京都は日本の古い都で、多くの歴史的な寺や神社があることで有名です。特に清水寺や金閣寺には、毎年たくさんの観光客が訪れます。また、季節ごとに美しい景色を楽しむことができるので、ぜひ一度訪れてみてください。",
        "私はSNSにはメリットとデメリットの両方があると考えています。まず、SNSを通じて世界中の人々と簡単につながり、情報をすばやく得ることができます。しかし、使いすぎると時間を無駄にしたり、個人情報が流出したりする問題もあります。したがって、SNSを正しく使うことが大切だと思います。",
        "私が最も誇りに思っている経験は、日本語能力試験に合格したことです。最初は文法や漢字が難しく、あきらめたいと思ったこともありました。しかし、毎日こつこつと勉強を続けた結果、目標の級に合格することができました。この経験を通して、努力の大切さを学びました。",
        "健康を維持するために、私は規則正しい運動とバランスの取れた食事を心がけています。週に三回ジムに通い、筋力トレーニングと有酸素運動をしています。また、十分な睡眠をとり、ストレスをためないように気をつけています。",
    ],
}


def main(langs):
    from coach import anticheat
    for lang in langs:
        res = json.loads((ROOT / "evaluate" / "results" / f"samples_{lang}.json").read_text(encoding="utf-8"))
        real, rows = [], []
        for name, r in res.items():
            d = r["data"]
            if not d.get("text", "").strip():
                continue
            p = anticheat.perplexity(d["text"])
            if p:
                real.append(p)
            f, dur = d["fluency"], max(d.get("duration") or 0, 1)
            fpm = 60 * ((f.get("fillers") or 0) + (f.get("repairs") or 0)) / dur
            rows.append((name, r["level"].get("cefr"), r["level"].get("group"), f["syllables_per_sec"], fpm, p))
        ai = [anticheat.perplexity(t) for t in AI[lang]]
        real.sort()
        print(f"\n{lang}: real answers n={len(real)} ppl min {real[0]:.1f}  5th pct {real[len(real) // 20]:.1f}  "
              f"median {st.median(real):.1f} | AI answers ppl {', '.join(f'{x:.1f}' for x in ai)}")
        smooth = sorted(r for r in rows if r[4] < anticheat.SMOOTH_FILLERS_PM)
        print(f"  real answers with < {anticheat.SMOOTH_FILLERS_PM} fillers/min: {len(smooth)} of {len(rows)}; "
              f"their speed (syll/s): " + ", ".join(f"{r[3]:.1f} {r[1] or '?'}" for r in
                                                   sorted(smooth, key=lambda r: -r[3])[:12]))
        print(f"  all real speeds: max {max(r[3] for r in rows):.2f}, learners (not C2) max "
              f"{max([r[3] for r in rows if r[1] != 'C2'] or [0]):.2f}, now limit {anticheat.SMOOTH_SPS[lang]}")
        lowest = sorted([r for r in rows if r[5]], key=lambda r: r[5])[:5]
        print("  most predictable real answers:", "; ".join(f"{r[0]} {r[1]} {r[5]:.1f}" for r in lowest))


if __name__ == "__main__":
    main(sys.argv[1:])
