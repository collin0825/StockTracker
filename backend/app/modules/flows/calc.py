"""The arithmetic of institutional flows. Pure: no database, no clock. Lists run from the oldest day to the newest."""
SHORT=5            # trading days of「近 5 日」
WINDOW=20          # trading days of「近 20 日」
STREAK=3           # shorter runs are not listed
STEADY=.1          # less than a tenth of an ordinary day more or less is no change


def values(shares,closes):
    """Shares × the close of that day, in dollars; None when a day with trading has no price at all.
    A day without a close (suspended, or only a block trade) counts at the last one before it."""
    out=[];last=None
    for net,close in zip(shares,closes):
        if close is not None:last=close
        if net and last is None:return None
        out.append(net*last if net else 0.0)
    return out


def summary(daily):
    """What one bubble and one line of the list say. `strength`: how much more is bought a day lately than over the
    whole window, measured by how much is moved on an ordinary day; +1 is one ordinary day more, every day."""
    long=daily[-WINDOW:];short=daily[-SHORT:]
    sum5,sum20=sum(short),sum(long);avg5,avg20=sum5/len(short),sum20/len(long);usual=sum(abs(x) for x in long)/len(long)
    return {'sum5':sum5,'sum20':sum20,'avg5':avg5,'avg20':avg20,'strength':(avg5-avg20)/usual if usual else 0.0}


def quadrant(sum5,strength):
    """Buying or selling over the last days, and whether it gets stronger."""
    if sum5==0:return 'flat'
    if abs(strength)<STEADY:return 'buying_on' if sum5>0 else 'selling_on'
    if sum5>0:return 'buying_more' if strength>0 else 'buying_less'
    return 'selling_less' if strength>0 else 'selling_more'


def streak(shares):
    """+4: bought on each of the last four days; -3: sold on three; 0: nothing on the last day."""
    if not shares or not shares[-1]:return 0
    up=shares[-1]>0;n=0
    for net in reversed(shares):
        if not net or (net>0)!=up:break
        n+=1
    return n if up else -n


def unbroken(calendar,covered):
    """The newest days in a row that are all there, and the day that is missing before them (None: nothing is).
    What comes after the last covered day is not published yet and does not count as a gap."""
    days=sorted(calendar);out=[]
    while days and days[-1] not in covered:days.pop()
    while days:
        day=days.pop()
        if day not in covered:return out[::-1],day
        out.append(day)
    return out[::-1],None
