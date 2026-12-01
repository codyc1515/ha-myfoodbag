"""Synthetic account responses, with no captured customer data."""
from copy import deepcopy
from datetime import date

from mfb.promotions import build_promotions


def account():
    orders = [{
        'deliveryWeek': week,
        'deliveryDate': {'actualDeliveryDate': day},
        'notifications': [{'discriminator': 'PromoApplied', 'textArgs': {'{0}': '40%'}}],
    } for week, day in [('W2030-01-06', '2030-01-05'), ('W2030-01-13', '2030-01-12')]]
    subscriptions = [{'subscriptionNumber': 'TEST',
                      'product': {'productName': 'Fresh Start for 4 people'}, 'orders': orders}]
    groups = [{
        'subscriptionNumber': 'TEST', 'week': order['deliveryWeek'],
        'triggers': [{'triggerId': 1, 'name': "It's out of my budget"},
                     {'triggerId': 2, 'name': 'Unrelated reason'}],
        'messages': [{
            'customerMessageId': 100, 'title': 'Are you sure?',
            'body': 'Get $25 off each of your next two deliveries',
            'linkedCustomerMessageTriggerIds': [1], 'termsAndConditions': 'Account eligibility applies.',
            'primaryCta': {'name': 'Apply Promo to Delivery', 'copyText': 'Sounds Good',
                           'actionLink': '/account/deliveries?deliveryWeek=' + order['deliveryWeek'] + '&promoCode=TEST25'},
        }],
    } for order in orders]
    reminder = {
        'subscriptionNumber': 'TEST', 'week': orders[0]['deliveryWeek'],
        'messageTypeCode': 'SkipPrevention',
        'messages': [{'customerMessageId': 200, 'title': "You've got an unused promocode",
                      'body': 'Take a delivery before your promo expires.'}],
    }
    return subscriptions, {'cancelSubscription': groups, 'deliveryActions': [reminder]}


def test_three_categories_and_deduplication():
    subscriptions, messages = account()
    result = build_promotions(subscriptions, messages, date(2030, 1, 1))
    assert len(result) == 4  # Two applied promotions, one retention offer, one reminder.
    offer = next(p for p in result if 'cancellation' in p.summary)
    assert '$25 off each' in offer.description
    assert 'TEST25' in offer.description
    assert "It's out of my budget" in offer.description
    assert 'Unrelated reason' not in offer.description
    assert 'Sounds Good' in offer.description
    assert 'Do not complete cancellation' in offer.description
    assert 'Account eligibility applies.' in offer.description
    assert len({p.uid for p in result}) == len(result)
    assert [p.uid for p in result] == [p.uid for p in build_promotions(subscriptions, messages, date(2030, 1, 1))]


def test_skip_reminders_retained_but_past_deliveries_and_unrelated_messages_excluded():
    subscriptions, messages = account()
    subscriptions[0]['orders'][0]['isSkipped'] = True
    messages['deliveryActions'].append({
        'subscriptionNumber': 'TEST', 'week': 'W2030-01-06', 'messageTypeCode': 'planYourWeek',
        'messages': [{'title': 'Promotional menu banner'}]})
    result = build_promotions(subscriptions, messages, date(2030, 1, 5))
    assert len(result) == 4
    assert 'currently skipped' in next(p for p in result if 'unused' in p.summary).description
    assert 'expiry date' in next(p for p in result if 'unused' in p.summary).description
    result = build_promotions(subscriptions, messages, date(2030, 1, 6))
    assert len(result) == 2
    assert not any('unused' in p.summary for p in result)
    assert build_promotions(subscriptions, messages, date(2030, 1, 13)) == []


def test_changed_offer_gets_new_identity_and_generic_cancellation_is_ignored():
    subscriptions, messages = account()
    original = next(p.uid for p in build_promotions(subscriptions, messages, date(2030, 1, 1))
                    if 'cancellation' in p.summary)
    changed = deepcopy(messages)
    for group in changed['cancelSubscription']:
        group['messages'][0]['body'] = 'Get $30 off your next delivery'
    result = build_promotions(subscriptions, changed, date(2030, 1, 1))
    assert next(p.uid for p in result if 'cancellation' in p.summary) != original
    for group in changed['cancelSubscription']:
        group['messages'][0]['primaryCta'] = {'name': 'Continue to Cancellation'}
    assert not any('cancellation' in p.summary for p in build_promotions(subscriptions, changed, date(2030, 1, 1)))
