"""What the phone tells the shopkeeper in its notification bar, and when.

The Android app (mobile/kk-native) asks for this plan now and then, keeps it and
shows every message at its time - also when the app is closed, and without
internet. So a plan reaches a week ahead: what is known today about a day to
come (dates, old udhar) is in it already.

  09:00  goods to order, goods whose date ends, last week's and last month's sales
  11:00  customers who have not paid for long; on Monday all udhar together
  21:00  today's sales

This file only chooses and words the messages; app.py (phone_alerts_api) brings
the facts. What only the phone knows - no internet, entries that wait, no backup
for a week - is planned in static/js/phone-alerts.js.
"""
from datetime import datetime, time, timedelta

MORNING, NOON, NIGHT = time(9), time(11), time(21)  # India time
DAYS = 7                      # so far ahead
EXPIRY_AT = (7, 3, 1, 0, -1)  # days before the date: not every day about the same packet
SHOW = 6                      # lines of a list, then "+3"
KEEP = timedelta(hours=6)     # a message of a moment ago is still in the plan: a phone may be late

# en, hinglish, hi
WORDS = {
    'g_udhar': ('Udhar', 'Udhar', 'उधार'), 'g_goods': ('Stock and expiry', 'Stock aur expiry', 'स्टॉक और एक्सपायरी'),
    'g_report': ('Sales', 'Bikri ka hisaab', 'बिक्री का हिसाब'), 'g_safe': ('Internet and backup', 'Internet aur backup', 'इंटरनेट और बैकअप'),
    'as_of': ('As of {time}', '{time} tak ki jaankari', '{time} तक की जानकारी'),
    'kg': ('{n} kg', '{n} kg', '{n} किलो'), 'Ltr': ('{n} litre', '{n} litre', '{n} लीटर'), 'Piece': ('{n} pcs', '{n} piece', '{n} पीस'),
    'more': ('+ {n} more', '+ {n} aur', '+ {n} और'),
    # goods to order
    'out1': ('{name} is finished', '{name} khatam ho gaya', '{name} ख़त्म हो गया'),
    'out1_text': ('Nothing left. Time to order.', 'Stock 0 hai. Naya maal mangwao.', 'स्टॉक 0 है। नया माल मँगवाएँ।'),
    'low1': ('{name} is running low', '{name} kam bacha hai', '{name} कम बचा है'),
    'low1_text': ('Only {left} left. Time to order.', 'Sirf {left} bacha hai. Naya maal mangwao.', 'सिर्फ़ {left} बचा है। नया माल मँगवाएँ।'),
    'low_many': ('{n} items to order', '{n} saaman mangwane hain', '{n} सामान मँगवाने हैं'),
    'out_line': ('{name}: finished', '{name}: khatam', '{name}: ख़त्म'), 'low_line': ('{name}: {left} left', '{name}: {left} bacha', '{name}: {left} बचा'),
    # dates
    'exp1_-1': ('{name} has expired', '{name} ki date nikal gayi', '{name} की तारीख़ निकल गई'), 'exp1_0': ('{name} expires today', '{name} aaj expire hoga', '{name} आज एक्सपायर होगा'),
    'exp1_1': ('{name} expires tomorrow', '{name} kal expire hoga', '{name} कल एक्सपायर होगा'), 'exp1_n': ('{name} expires in {n} days', '{name} {n} din me expire hoga', '{name} {n} दिन में एक्सपायर होगा'),
    'exp1_text': ('{left} in the shop. Sell it soon or put an offer on it.', '{left} dukaan me hai. Jaldi becho ya offer lagao.', '{left} दुकान में है। जल्दी बेचें या ऑफ़र लगाएँ।'),
    'exp1_over': ('{left} in the shop. Take it out, do not sell it.', '{left} dukaan me hai. Ise hata do, becho mat.', '{left} दुकान में है। इसे हटा दें, बेचें नहीं।'),
    'exp_many': ('{n} items: the date is near', '{n} saaman ki date paas hai', '{n} सामान की तारीख़ पास है'),
    'exp_line_-1': ('{name}: expired', '{name}: date nikal gayi', '{name}: तारीख़ निकल गई'), 'exp_line_0': ('{name}: today', '{name}: aaj', '{name}: आज'),
    'exp_line_1': ('{name}: tomorrow', '{name}: kal', '{name}: कल'), 'exp_line_n': ('{name}: in {n} days', '{name}: {n} din me', '{name}: {n} दिन में'),
    # customers who do not pay
    'late1': ('{name} has not paid for {n} days', '{name} ne {n} din se paisa nahi diya', '{name} ने {n} दिन से पैसा नहीं दिया'),
    'late1_text': ('{rs} due. Tap to remind them on WhatsApp.', '{rs} baaki hai. Dabao aur WhatsApp par yaad dilao.', '{rs} बाक़ी है। दबाएँ और WhatsApp पर याद दिलाएँ।'),
    'late_many': ('{n} customers have not paid for long', '{n} grahak ne kai din se paisa nahi diya', '{n} ग्राहकों ने कई दिन से पैसा नहीं दिया'),
    'late_line': ('{name}: {rs}, {n} days', '{name}: {rs}, {n} din se', '{name}: {rs}, {n} दिन से'),
    'late_short': ('Udhar to collect', 'Udhar wapas lena hai', 'उधार वापस लेना है'),
    'owe': ('{rs} udhar to collect', '{rs} udhar wapas lena hai', '{rs} उधार वापस लेना है'),
    'owe_text1': ('From 1 customer: {name}.', '1 grahak se: {name}.', '1 ग्राहक से: {name}।'), 'owe_text': ('From {n} customers. Most: {name}, {most}.', '{n} grahak se. Sabse zyada: {name}, {most}.', '{n} ग्राहकों से। सबसे ज़्यादा: {name}, {most}।'),
    # reports
    'day': ("Today's sales: {rs}", 'Aaj ki bikri {rs}', 'आज की बिक्री {rs}'), 'day_short': ("Today's report is ready", 'Aaj ka hisaab taiyar hai', 'आज का हिसाब तैयार है'),
    'day_none': ('No bill today', 'Aaj koi bill nahi bana', 'आज कोई बिल नहीं बना'),
    'week': ("Last week's sales: {rs}", 'Pichhle hafte ki bikri {rs}', 'पिछले हफ़्ते की बिक्री {rs}'), 'week_short': ("Last week's report is ready", 'Pichhle hafte ka hisaab taiyar hai', 'पिछले हफ़्ते का हिसाब तैयार है'),
    'month': ("Last month's sales: {rs}", 'Pichhle mahine ki bikri {rs}', 'पिछले महीने की बिक्री {rs}'), 'month_short': ("Last month's report is ready", 'Pichhle mahine ka hisaab taiyar hai', 'पिछले महीने का हिसाब तैयार है'),
    'bills1': ('1 bill', '1 bill', '1 बिल'), 'bills': ('{n} bills', '{n} bill', '{n} बिल'),
    'profit': ('Profit {rs}', 'Munafa {rs}', 'मुनाफ़ा {rs}'), 'loss': ('Loss {rs}', 'Nuksan {rs}', 'नुक़सान {rs}'),
    'cost': ('Expenses {rs}', 'Kharcha {rs}', 'खर्चा {rs}'),
    'spent': ('(after expenses of {rs})', '(kharcha {rs} ghata kar)', '(खर्चा {rs} घटाकर)'),
    'given': ('Udhar given {rs}', 'Udhar diya {rs}', 'उधार दिया {rs}'), 'got': ('Udhar received {rs}', 'Udhar wapas aaya {rs}', 'उधार वापस आया {rs}'),
    'up': ('{n}% more than before', 'pehle se {n}% zyada', 'पहले से {n}% ज़्यादा'), 'down': ('{n}% less than before', 'pehle se {n}% kam', 'पहले से {n}% कम'),
}
LANGS = {'en': 0, 'hinglish': 1, 'hi': 2}


def rupees(amount):
    """125000.4 -> '₹1,25,000': a notification needs no paise."""
    whole = str(int(round(abs(amount or 0))))
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ('-' if (amount or 0) <= -0.5 else '') + '₹' + ','.join(groups + [tail])


def quantity(n, unit, lang='hinglish'):
    return WORDS[unit][LANGS.get(lang, 1)].format(n=f'{round(n or 0, 3):g}')


def make_plan(facts, lang='hinglish'):
    """[{id, at, kind, group, title, text, lines, link, short, wait}], in order of time.

    facts: now (India time); off = kinds that are switched off; low = [{id, name, left, out, since}];
    goods = [{id, name, left, date}]; owing = [{id, name, amount, since}]; day / week / month =
    {sales, bills, profit (what is left), spent, given, got, before} or None (staff mode, or not known yet).
    """
    column, now, off = LANGS.get(lang, 1), facts['now'], facts['off']
    today, out = now.date(), []

    def w(key, **values):
        return WORDS[key][column].format(**values)

    def lines_of(rows):
        return rows if len(rows) <= SHOW else rows[:SHOW - 1] + [w('more', n=len(rows) - SHOW + 1)]

    def add(kind, day, at, group, title, text, link, lines=(), short=None, wait=False):
        when = datetime.combine(day, at)
        if kind not in off and when > now - KEEP:
            out.append({'id': f'{kind}-{day}', 'at': when, 'kind': kind, 'group': group, 'title': title, 'text': text,
                        'lines': lines_of(list(lines)), 'link': link, 'short': short, 'wait': wait})

    for n in range(DAYS + 1):
        day = today + timedelta(days=n)
        morning = datetime.combine(day, MORNING)

        # Goods to order: what became low since yesterday morning; on Monday all of them.
        low = [p for p in facts['low'] if day.weekday() == 0 or (p['since'] and morning - timedelta(days=1) < p['since'] <= morning)]
        low.sort(key=lambda p: (not p['out'], p['name'].lower()))
        if len(low) == 1:
            p, key = low[0], 'out1' if low[0]['out'] else 'low1'
            add('stock', day, MORNING, 'goods', w(key, name=p['name']), w(key + '_text', left=p['left']), f"/refill-stock?id={p['id']}")
        elif low:
            rows = [w('out_line' if p['out'] else 'low_line', name=p['name'], left=p['left']) for p in low]
            add('stock', day, MORNING, 'goods', w('low_many', n=len(low)), ' · '.join(rows[:3]), '/low-stock', rows)

        # Dates that end
        ends = sorted((((p['date'] - day).days, p['name'], p) for p in facts['goods'] if (p['date'] - day).days in EXPIRY_AT), key=lambda x: x[:2])
        if len(ends) == 1:
            left, name, p = ends[0]
            key = f'exp1_{left}' if left < 2 else 'exp1_n'
            add('expiry', day, MORNING, 'goods', w(key, name=name, n=left), w('exp1_over' if left < 0 else 'exp1_text', left=p['left']), '/expiry-alert')
        elif ends:
            rows = [w(f'exp_line_{left}' if left < 2 else 'exp_line_n', name=name, n=left) for left, name, _ in ends]
            add('expiry', day, MORNING, 'goods', w('exp_many', n=len(ends)), ' · '.join(rows[:3]), '/expiry-alert', rows)

        # Customers who have not paid for 15, 30, 45, 60, 90, 120 ... days
        late = [((day - p['since']).days, p) for p in facts['owing'] if p['since']]
        late = sorted([(d, p) for d, p in late if d in (15, 45) or (d and d % 30 == 0)], key=lambda x: -x[1]['amount'])
        if len(late) == 1:
            d, p = late[0]
            add('late', day, NOON, 'udhar', w('late1', name=p['name'], n=d), w('late1_text', rs=rupees(p['amount'])),
                f"/pending-credits?id={p['id']}", short=w('late_short'))
        elif late:
            rows = [w('late_line', name=p['name'], rs=rupees(p['amount']), n=d) for d, p in late]
            add('late', day, NOON, 'udhar', w('late_many', n=len(late)), ' · '.join(rows[:3]), '/pending-credits', rows, w('late_short'))

        # All udhar together, once a week
        owing = sorted(facts['owing'], key=lambda p: -p['amount'])
        if day.weekday() == 0 and owing:
            most = owing[0]
            add('udhar', day, NOON, 'udhar', w('owe', rs=rupees(sum(p['amount'] for p in owing))),
                w('owe_text1' if len(owing) == 1 else 'owe_text', n=len(owing), name=most['name'], most=rupees(most['amount'])),
                '/pending-credits', [f"{p['name']}: {rupees(p['amount'])}" for p in owing] if len(owing) > 1 else (), w('late_short'))

    # Sales: only what is known for certain, so never for a day to come. "wait": the
    # phone first asks the server once more, because another phone may have made bills.
    def report(kind, day, at, d, link, compare=False):
        parts = [w('bills1') if d['bills'] == 1 else w('bills', n=d['bills'])]
        if compare and d.get('before'):
            change = round((d['sales'] - d['before']) / d['before'] * 100)
            if change:
                parts.append(w('up' if change > 0 else 'down', n=abs(change)))
        # The rent of a month is no loss of one day: that day the two are told side by side.
        apart = kind == 'day' and d.get('spent') and d['profit'] < 0
        if apart:
            goods = round(d['profit'] + d['spent'], 2)
            parts += [w('loss' if goods < 0 else 'profit', rs=rupees(abs(goods))), w('cost', rs=rupees(d['spent']))]
        elif d['profit'] or d.get('spent'):
            parts.append(w('loss' if d['profit'] < 0 else 'profit', rs=rupees(abs(d['profit']))) + (' ' + w('spent', rs=rupees(d['spent'])) if d.get('spent') else ''))
        parts += [w(k, rs=rupees(d[k])) for k in ('given', 'got') if d.get(k)]
        add(kind, day, at, 'report', w(kind, rs=rupees(d['sales'])) if d['bills'] else w('day_none'), ' · '.join(parts if d['bills'] else parts[1:]),
            link, short=w(kind + '_short'), wait=True)

    day, week, month = facts['day'], facts['week'], facts['month']
    if day and (day['bills'] or day.get('got')):
        report('day', today, NIGHT, day, '/sales-report?period=daily')
    if week and week['bills']:
        report('week', week['on'], MORNING, week, '/sales-report?period=lastweek', True)
    if month and month['bills']:
        report('month', month['on'], MORNING, month, '/sales-report?period=lastmonth', True)
    return sorted(out, key=lambda x: (x['at'], x['kind']))


def names(lang='hinglish'):
    """What Android shows in its own settings, one switch per group, and the note on an old message."""
    column = LANGS.get(lang, 1)
    return {g: WORDS['g_' + g][column] for g in ('udhar', 'goods', 'report', 'safe')}, WORDS['as_of'][column]
