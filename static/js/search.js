/*
 * Kirana Konnect - finding items and customers the way people type them.
 *
 *   KK.search(typed, list, read) -> the matching entries, best first
 *       read(entry) = { name, code, phone, type }   code: barcode, type: category
 *
 * "daal", "dal" and "दाल" are one word here; so are "chawal", "chaval" and
 * "चावल". Everyday English and Hindi names of the same thing also match
 * (sugar = chini). Looser matches are only used when nothing closer exists.
 */
(function () {
    'use strict';
    var CONS = { 'क': 'k', 'ख': 'k', 'ग': 'g', 'घ': 'g', 'ङ': 'n', 'च': 'C', 'छ': 'C', 'ज': 'j', 'झ': 'j', 'ञ': 'n', 'ट': 't', 'ठ': 't', 'ड': 'd', 'ढ': 'd', 'ण': 'n',
                 'त': 't', 'थ': 't', 'द': 'd', 'ध': 'd', 'न': 'n', 'प': 'p', 'फ': 'f', 'ब': 'b', 'भ': 'b', 'म': 'm', 'य': 'y', 'र': 'r', 'ल': 'l', 'व': 'v', 'श': 's', 'ष': 's', 'स': 's', 'ह': 'h', 'ळ': 'l' };
    var VOWEL = { 'अ': 'a', 'आ': 'a', 'इ': 'i', 'ई': 'i', 'उ': 'u', 'ऊ': 'u', 'ए': 'e', 'ऐ': 'e', 'ओ': 'o', 'औ': 'o', 'ऑ': 'o', 'ऍ': 'e', 'ऋ': 'ri' };
    var SIGN = { 'ा': 'a', 'ि': 'i', 'ी': 'i', 'ु': 'u', 'ू': 'u', 'े': 'e', 'ै': 'e', 'ो': 'o', 'ौ': 'o', 'ॉ': 'o', 'ॅ': 'e', 'ृ': 'ri', '्': '' };

    // Hindi letters -> the sounds they stand for (न + म + क = "namak").
    function spell(word) {
        var out = '', s = (word.normalize ? word.normalize('NFD') : word).replace(/[़ः\u200c\u200d]/g, '');
        for (var i = 0; i < s.length; i++) {
            var c = s[i], next = s[i + 1];
            if (CONS[c]) out += CONS[c] + (next && SIGN[next] == null ? 'a' : '');
            else out += VOWEL[c] || (SIGN[c] != null ? SIGN[c] : c === 'ं' || c === 'ँ' ? 'n' : c);
        }
        return out;
    }
    // One spelling for all spellings that sound the same.
    function sound(word) {
        var w = word;
        if (/^\d+$/.test(w)) return w;
        if (/[\u0900-\u097f]/.test(w)) w = spell(w);
        else {
            w = w.replace(/tion/g, 'san').replace(/cch|chh|ch/g, 'C').replace(/ow(?=[^aeiou])/g, 'o').replace(/sh/g, 's').replace(/ph/g, 'f').replace(/ck/g, 'k').replace(/x/g, 'ks')
                 .replace(/c(?=[eiy])/g, 's').replace(/c/g, 'k').replace(/q/g, 'k').replace(/([kgjtdbC])h/g, '$1').replace(/w/g, 'v').replace(/z/g, 'j')
                 .replace(/ee|ea/g, 'i').replace(/oo/g, 'u').replace(/er$/, 'r');
        }
        w = w.replace(/([^aeiou])e$/, '$1').replace(/a+[iy]a?/g, 'e').replace(/au/g, 'o').replace(/(.)\1+/g, '$1').replace(/([^aeiou])y/g, '$1i').replace(/ii+/g, 'i').replace(/n(?=[pbm])/g, 'm');
        return w.charAt(0) + w.slice(1).replace(/a/g, '').replace(/(.)\1+/g, '$1');
    }

    // The same thing under other names. The first letters must be typed in full.
    var SAME = ['chini cheeni sugar shakkar', 'namak salt', 'doodh milk', 'tel oil', 'chawal rice', 'atta aata flour', 'dal pulses lentil', 'toor tur tuar arhar', 'chana gram', 'haldi turmeric',
                'mirch mirchi chilli chili', 'jeera cumin', 'dhania coriander', 'sabun soap', 'anda ande egg eggs', 'makhan butter बटर', 'dahi curd', 'chai tea patti', 'biscuit biskut biskit cookies',
                'gud gur jaggery', 'sooji suji rava semolina', 'aloo potato', 'pyaz onion kanda', 'lehsun garlic', 'adrak ginger', 'moongfali mungfali peanut groundnut', 'kaju cashew', 'badam almond',
                'kishmish raisin', 'agarbatti incense', 'machis matchbox matches', 'mombatti candle', 'jhadu broom', 'manjan toothpaste paste', 'chaach chhachh buttermilk mattha', 'saunf fennel',
                'elaichi cardamom', 'laung clove', 'poha chivda', 'achar pickle', 'pani water', 'namkeen snacks', 'detergent surf washing', 'gehu gehun wheat', 'besan gramflour', 'kela banana',
                'nariyal coconut', 'imli tamarind', 'methi fenugreek', 'rai sarso sarson mustard', 'til sesame', 'sirka vinegar', 'shahad honey', 'sabudana sago', 'जी g', 'kg kilo', 'ml mili', 'g gm gram',
                'litre liter ltr l', 'packet pkt पैकेट', 'powder पाउडर', 'chocolate चॉकलेट', 'cake केक', 'cell battery सेल बैटरी', 'led एलईडी', 'ketchup sauce केचप सॉस', 'surajmukhi sunflower', 'urad उड़द', 'razor रेज़र', 'phenyl फिनाइल',
                'balm बाम', 'handwash हैंडवॉश', 'pad पैड', 'sanitary सैनिटरी', 'chewing च्युइंग', 'scrubber जूना'];
    var OTHER = {};
    SAME.forEach(function (row) {
        var keys = row.split(' ').map(sound);
        keys.forEach(function (k) { OTHER[k] = keys; });
    });

    var LETTERS = /[^a-z0-9\u0900-\u097f]+/;
    function digits(s) { return s.replace(/[०-९]/g, function (d) { return '०१२३४५६७८९'.indexOf(d); }); }
    function split(s) { return digits(String(s || '').toLowerCase()).split(LETTERS).filter(Boolean); }
    var seen = {}, seenCount = 0;
    function known(name) {
        if (Object.prototype.hasOwnProperty.call(seen, name)) return seen[name];
        if (++seenCount > 8000) { seen = {}; seenCount = 1; }
        var words = split(name), keys = words.map(sound);
        return (seen[name] = { plain: digits(String(name).toLowerCase()), glued: words.join(''), words: words, keys: keys, gluedKey: keys.join('') });
    }
    // One wrong, missing or extra letter?
    function nearly(a, b) {
        if (Math.abs(a.length - b.length) > 1) return false;
        var i = 0, x = a.length - 1, y = b.length - 1;
        while (i < a.length && i < b.length && a[i] === b[i]) i++;
        while (x >= i && y >= i && a[x] === b[y]) { x--; y--; }
        return x - i < 1 && y - i < 1;
    }
    var FAR = 5, NONE = 9;
    // 0 a word of the name ("dal": Toor Dal before Dalda), 0.5 the name starts
    // with it, 1 somewhere in the name, 2 sounds the same, 3 another name of the
    // same thing, 4 its category, 5 one letter wrong
    function level(w, n, type) {
        if (n.words.indexOf(w.text) >= 0) return 0;
        if (n.plain.indexOf(w.text) === 0) return 0.5;
        if (n.plain.indexOf(w.text) > 0 || (w.text.length > 2 && n.glued.indexOf(w.text) >= 0)) return 1;
        var i, k = w.key, enough = k.length > 1 || w.hindi;
        if (n.keys.indexOf(k) >= 0) return enough ? 1.5 : 2;
        for (i = 0; enough && i < n.keys.length; i++) if (n.keys[i].indexOf(k) === 0) return 2;
        if (k.length > 3 && n.gluedKey.indexOf(k) >= 0) return 2;
        for (i = 0; w.other && i < n.keys.length; i++) if (w.other.indexOf(n.keys[i]) >= 0) return 3;
        if (type && w.text.length > 2 && type.indexOf(w.text) === 0) return 4;
        for (i = 0; k.length > 2 && w.text.length > 3 && i < n.keys.length; i++) if (n.keys[i].length > 2 && nearly(k, n.keys[i])) return FAR;
        return NONE;
    }
    KK.search = function (typed, list, read) {
        var words = split(typed).map(function (x) { var k = sound(x); return { text: x, key: k, hindi: /[\u0900-\u097f]/.test(x), other: OTHER[k] }; });
        if (!words.length) return [];
        var code = words.map(function (w) { return w.text; }).join(''), isNumber = /^\d{3,}$/.test(code), hits = [];
        list.forEach(function (entry, at) {
            var r = read(entry), worst = 0, i;
            if ((r.code && String(r.code).toLowerCase() === code) || (isNumber && r.phone && String(r.phone).indexOf(code) >= 0)) worst = -1;
            else {
                var n = known(r.name || '');
                for (i = 0; i < words.length && worst < NONE; i++) worst = Math.max(worst, level(words[i], n, r.type));
            }
            if (worst < NONE) hits.push({ entry: entry, rank: worst, at: at });
        });
        if (hits.some(function (h) { return h.rank < FAR; })) hits = hits.filter(function (h) { return h.rank < FAR; });
        return hits.sort(function (a, b) { return a.rank - b.rank || a.at - b.at; }).map(function (h) { return h.entry; });
    };
    KK.search.item = function (p) { return { name: p.name, code: p.barcode, type: p.category }; };
    KK.search.person = function (c) { return { name: c.name, phone: c.phone }; };
})();
