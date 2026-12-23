import hashlib
import hmac
import uuid
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO

import qrcode
import razorpay
from PIL import Image, ImageDraw, ImageFont
from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.core.files import File
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from buses.models import Schedule
from .models import Booking, Ticket

MAX_SEATS_PER_BOOKING = 6
CONCESSION_DISCOUNTS = {
    'GENERAL': Decimal('0.00'),
    'STUDENT': Decimal('0.25'),
    'SENIOR': Decimal('0.25'),
}


def _calc_fares(unit_fare, num_seats, concession_type):
    base_total = (Decimal(str(unit_fare)) * num_seats).quantize(Decimal('0.01'))
    rate = CONCESSION_DISCOUNTS.get(concession_type, Decimal('0.00'))
    discount_total = (base_total * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    final_total = (base_total - discount_total).quantize(Decimal('0.01'))
    per_seat_base = Decimal(str(unit_fare)).quantize(Decimal('0.01'))
    per_seat_discount = (per_seat_base * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    per_seat_final = (per_seat_base - per_seat_discount).quantize(Decimal('0.01'))
    return base_total, discount_total, final_total, per_seat_base, per_seat_discount, per_seat_final


def _load_font(size, bold=False):
    candidates = [
        'C:/Windows/Fonts/segoeuib.ttf' if bold else 'C:/Windows/Fonts/segoeui.ttf',
        'C:/Windows/Fonts/arialbd.ttf' if bold else 'C:/Windows/Fonts/arial.ttf',
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


@login_required
def select_seat(request, schedule_id):
    schedule = get_object_or_404(Schedule.objects.select_related('bus', 'route'), id=schedule_id)
    booked_seats = list(
        Booking.objects.filter(
            schedule=schedule,
            status__in=['CONFIRMED', 'COMPLETED'],
        ).values_list('seat_number', flat=True)
    )

    # Support round-trip chaining from search page
    return_schedule_id = request.GET.get('return_schedule') or request.POST.get('return_schedule')
    return_schedule = None
    if return_schedule_id:
        return_schedule = Schedule.objects.filter(id=return_schedule_id, is_active=True).select_related('bus', 'route').first()

    if request.method == 'POST':
        raw_seats = (request.POST.get('seat_numbers') or request.POST.get('seat_number') or '').strip()
        if not raw_seats:
            messages.error(request, 'Please select at least one seat.')
            return redirect('select_seat', schedule_id=schedule_id)

        try:
            selected_seats = sorted({int(s.strip()) for s in raw_seats.split(',') if s.strip()})
        except ValueError:
            messages.error(request, 'Invalid seat selection.')
            return redirect('select_seat', schedule_id=schedule_id)

        if not selected_seats or len(selected_seats) > MAX_SEATS_PER_BOOKING:
            messages.error(request, f'Please select between 1 and {MAX_SEATS_PER_BOOKING} seats.')
            return redirect('select_seat', schedule_id=schedule_id)

        invalid = [s for s in selected_seats if s < 1 or s > schedule.bus.total_seats]
        if invalid:
            messages.error(request, 'Selected seat number is out of range.')
            return redirect('select_seat', schedule_id=schedule_id)

        conflict = [s for s in selected_seats if s in booked_seats]
        if conflict:
            messages.error(request, f'Seat(s) {", ".join(map(str, conflict))} already booked.')
            return redirect('select_seat', schedule_id=schedule_id)

        request.session['booking_data'] = {
            'schedule_id': schedule.id,
            'seat_numbers': selected_seats,
            'seat_number': selected_seats[0],
        }
        if return_schedule:
            request.session['pending_return_schedule_id'] = return_schedule.id
        request.session.modified = True
        return redirect('confirm_booking')

    seats_list = list(range(1, schedule.bus.total_seats + 1))
    context = {
        'schedule': schedule,
        'seats': seats_list,
        'booked_seats': booked_seats,
        'max_seats': MAX_SEATS_PER_BOOKING,
        'return_schedule': return_schedule,
    }
    return render(request, 'bookings/select_seat.html', context)


@login_required
def confirm_booking(request):
    booking_data = request.session.get('booking_data')
    if not booking_data:
        messages.error(request, 'No active booking session.')
        return redirect('home')

    schedule = get_object_or_404(Schedule.objects.select_related('bus', 'route'), id=booking_data['schedule_id'])
    seat_numbers = booking_data.get('seat_numbers') or [booking_data['seat_number']]

    if request.method == 'POST':
        passenger_name = (request.POST.get('passenger_name') or '').strip()
        passenger_phone = (request.POST.get('passenger_phone') or '').strip()
        concession_type = (request.POST.get('concession_type') or 'GENERAL').strip().upper()
        if concession_type not in CONCESSION_DISCOUNTS:
            concession_type = 'GENERAL'

        if not passenger_name or not passenger_phone:
            messages.error(request, 'Please provide passenger details.')
            return redirect('confirm_booking')

        already_booked = Booking.objects.filter(
            schedule=schedule,
            seat_number__in=seat_numbers,
            status__in=['CONFIRMED', 'COMPLETED'],
        ).values_list('seat_number', flat=True)
        if already_booked:
            messages.error(request, f'Seat(s) {", ".join(map(str, already_booked))} were just booked by someone else.')
            return redirect('select_seat', schedule_id=schedule.id)

        request.session['booking_data']['passenger_name'] = passenger_name
        request.session['booking_data']['passenger_phone'] = passenger_phone
        request.session['booking_data']['concession_type'] = concession_type
        request.session.modified = True
        return redirect('payment_page')

    base_total, _, final_total, _, _, _ = _calc_fares(schedule.fare, len(seat_numbers), 'GENERAL')
    context = {
        'schedule': schedule,
        'seat_numbers': seat_numbers,
        'seat_number': seat_numbers[0],
        'base_total': base_total,
        'final_total': final_total,
        'concession_choices': Booking.CONCESSION_CHOICES,
    }
    return render(request, 'bookings/confirm_booking.html', context)


@login_required
def payment_page(request):
    booking_data = request.session.get('booking_data')
    if not booking_data or 'passenger_name' not in booking_data:
        messages.error(request, 'No active booking session.')
        return redirect('home')

    schedule = get_object_or_404(Schedule.objects.select_related('bus', 'route'), id=booking_data['schedule_id'])
    seat_numbers = booking_data.get('seat_numbers') or [booking_data['seat_number']]
    passenger_name = booking_data['passenger_name']
    passenger_phone = booking_data['passenger_phone']
    concession_type = booking_data.get('concession_type', 'GENERAL')

    base_total, discount_total, final_total, _, _, _ = _calc_fares(
        schedule.fare, len(seat_numbers), concession_type
    )
    amount_paise = int(final_total * 100)

    demo_mode = False
    razorpay_order = None

    try:
        if 'YourKeyHere' in settings.RAZORPAY_KEY_ID:
            raise ValueError('Demo keys configured')
        client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
        razorpay_order = client.order.create({
            'amount': amount_paise,
            'currency': 'INR',
            'payment_capture': 1,
        })
        request.session['razorpay_order_id'] = razorpay_order['id']
        request.session.modified = True
    except Exception:
        demo_mode = True

    context = {
        'schedule': schedule,
        'seat_numbers': seat_numbers,
        'seat_number': seat_numbers[0],
        'passenger_name': passenger_name,
        'passenger_phone': passenger_phone,
        'concession_type': concession_type,
        'concession_label': dict(Booking.CONCESSION_CHOICES).get(concession_type, 'General'),
        'base_total': base_total,
        'discount_total': discount_total,
        'booking_amount': final_total,
        'razorpay_order': razorpay_order,
        'razorpay_key_id': settings.RAZORPAY_KEY_ID,
        'demo_mode': demo_mode,
    }
    return render(request, 'bookings/payment.html', context)


@csrf_exempt
@login_required
def payment_verify(request):
    if request.method != 'POST':
        return redirect('home')

    booking_data = request.session.get('booking_data')
    if not booking_data:
        messages.error(request, 'Session expired. Please try again.')
        return redirect('home')

    is_demo = request.POST.get('demo_payment') == '1'
    if not is_demo:
        razorpay_payment_id = request.POST.get('razorpay_payment_id', '')
        razorpay_order_id = request.POST.get('razorpay_order_id', '')
        razorpay_signature = request.POST.get('razorpay_signature', '')

        key_secret = settings.RAZORPAY_KEY_SECRET.encode('utf-8')
        msg = f"{razorpay_order_id}|{razorpay_payment_id}".encode('utf-8')
        generated_sig = hmac.new(key_secret, msg, hashlib.sha256).hexdigest()

        if generated_sig != razorpay_signature:
            messages.error(request, 'Payment verification failed! Please contact support.')
            return redirect('home')
    else:
        razorpay_payment_id = f"DEMO-{uuid.uuid4().hex[:10].upper()}"

    seat_numbers = booking_data.get('seat_numbers') or [booking_data['seat_number']]
    concession_type = booking_data.get('concession_type', 'GENERAL')
    group_code = f"GRP{uuid.uuid4().hex[:8].upper()}"

    try:
        with transaction.atomic():
            schedule = Schedule.objects.select_for_update().select_related('bus', 'route').get(
                id=booking_data['schedule_id']
            )
            _, _, _, per_seat_base, per_seat_discount, per_seat_final = _calc_fares(
                schedule.fare, len(seat_numbers), concession_type
            )

            existing = list(
                Booking.objects.filter(
                    schedule=schedule,
                    seat_number__in=seat_numbers,
                    status__in=['CONFIRMED', 'COMPLETED'],
                ).values_list('seat_number', flat=True)
            )
            if existing:
                messages.error(request, f'Seat(s) {", ".join(map(str, existing))} are already booked.')
                return redirect('select_seat', schedule_id=schedule.id)

            created_tickets = []
            for seat_num in seat_numbers:
                booking = Booking.objects.create(
                    user=request.user,
                    schedule=schedule,
                    seat_number=seat_num,
                    booking_group=group_code,
                    passenger_name=booking_data['passenger_name'],
                    passenger_phone=booking_data['passenger_phone'],
                    concession_type=concession_type,
                    base_fare=per_seat_base,
                    discount_amount=per_seat_discount,
                    travel_date=schedule.travel_date,
                    amount=per_seat_final,
                    payment_id=razorpay_payment_id,
                    status='CONFIRMED',
                )
                ticket = Ticket.objects.create(booking=booking)
                qr_data = (
                    f"Ticket: {ticket.ticket_number} | Booking: {booking.booking_id} | "
                    f"Name: {booking.passenger_name} | Bus: {schedule.bus.bus_number} | "
                    f"Route: {schedule.route.source} to {schedule.route.destination} | "
                    f"Date: {schedule.travel_date} | Seat: {seat_num} | "
                    f"Quota: {concession_type} | Status: CONFIRMED"
                )
                qr = qrcode.make(qr_data)
                blob = BytesIO()
                qr.save(blob, 'JPEG')
                ticket.qr_code.save(f'qr_{ticket.ticket_number}.jpg', File(blob), save=True)
                created_tickets.append(ticket)

            schedule.available_seats = max(0, schedule.available_seats - len(seat_numbers))
            schedule.save(update_fields=['available_seats'])
    except IntegrityError:
        messages.error(request, 'One of the selected seats was just booked. Please try again.')
        return redirect('select_seat', schedule_id=booking_data['schedule_id'])

    # Send confirmation email (console backend prints it in dev)
    if request.user.email:
        seat_str = ', '.join(f'{s:02d}' for s in seat_numbers)
        ticket_nums = ', '.join(t.ticket_number for t in created_tickets)
        send_mail(
            subject=f'GovBus Ticket Confirmed: {schedule.route.source} to {schedule.route.destination}',
            message=(
                f'Hello {booking_data["passenger_name"]},\n\n'
                f'Your GovBus booking is confirmed!\n'
                f'Tickets: {ticket_nums}\n'
                f'Route: {schedule.route.source} -> {schedule.route.destination}\n'
                f'Date: {schedule.travel_date} at {schedule.departure_time.strftime("%H:%M")}\n'
                f'Bus: {schedule.bus.bus_number} ({schedule.bus.bus_type})\n'
                f'Seat(s): {seat_str}\n'
                f'Payment ID: {razorpay_payment_id}\n\n'
                f'Safe journey!\nGovBus Team'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[request.user.email],
            fail_silently=True,
        )

    del request.session['booking_data']
    request.session.pop('razorpay_order_id', None)

    # Round-trip continuation: take user straight to return bus seat selection
    pending_return_id = request.session.pop('pending_return_schedule_id', None)
    request.session.modified = True

    seat_label = ', '.join(f'{s:02d}' for s in seat_numbers)
    if pending_return_id:
        messages.success(
            request,
            f'Outbound booked (Seat {seat_label}, Payment ID: {razorpay_payment_id})! Now select your return seat(s).'
        )
        return redirect('select_seat', schedule_id=pending_return_id)

    messages.success(
        request,
        f'Payment Successful! {len(created_tickets)} ticket(s) confirmed (Seat {seat_label}). Payment ID: {razorpay_payment_id}'
    )
    return redirect('ticket_view', ticket_id=created_tickets[0].id)


@login_required
def my_bookings(request):
    bookings = (
        request.user.bookings
        .select_related('schedule__bus', 'schedule__route', 'ticket', 'review')
        .order_by('-booking_date')
    )
    return render(request, 'bookings/my_bookings.html', {'bookings': bookings})


@login_required
def ticket_view(request, ticket_id):
    ticket = get_object_or_404(
        Ticket.objects.select_related('booking__schedule__bus', 'booking__schedule__route', 'verified_by'),
        id=ticket_id,
    )
    if ticket.booking.user != request.user and not request.user.is_staff:
        messages.error(request, 'You do not have permission to view this ticket.')
        return redirect('my_bookings')

    sibling_tickets = []
    if ticket.booking.booking_group:
        sibling_tickets = list(
            Ticket.objects.filter(booking__booking_group=ticket.booking.booking_group)
            .exclude(id=ticket.id)
            .select_related('booking')
            .order_by('booking__seat_number')
        )

    stops = ticket.booking.schedule.route.stops.all()
    return render(request, 'bookings/ticket.html', {
        'ticket': ticket,
        'sibling_tickets': sibling_tickets,
        'stops': stops,
    })


@login_required
def ticket_pdf(request, ticket_id):
    """Generate a real downloadable PDF ticket using Pillow (zero extra dependencies)."""
    ticket = get_object_or_404(
        Ticket.objects.select_related('booking__schedule__bus', 'booking__schedule__route'),
        id=ticket_id,
    )
    if ticket.booking.user != request.user and not request.user.is_staff:
        return HttpResponse('Forbidden', status=403)

    b = ticket.booking
    s = b.schedule
    stops = list(s.route.stops.values_list('stop_name', flat=True))

    W, H = 900, 1220
    img = Image.new('RGB', (W, H), '#f8f9fa')
    draw = ImageDraw.Draw(img)

    font_title = _load_font(42, bold=True)
    font_sub = _load_font(22, bold=False)
    font_h = _load_font(26, bold=True)
    font_label = _load_font(18, bold=False)
    font_val = _load_font(24, bold=True)
    font_small = _load_font(17, bold=False)

    # Outer card
    draw.rounded_rectangle([35, 35, W - 35, H - 35], radius=24, fill='#ffffff', outline='#dee2e6', width=3)
    # Header bar
    draw.rounded_rectangle([35, 35, W - 35, 175], radius=24, fill='#d94f4f')
    draw.rectangle([35, 130, W - 35, 175], fill='#d94f4f')
    draw.text((W // 2, 85), 'NAMMABUS', fill='#ffffff', font=font_title, anchor='mm')
    draw.text((W // 2, 135), 'DIGITAL BUS E-TICKET  |  TAMIL NADU SMART TRANSIT', fill='#fdecec', font=font_small, anchor='mm')

    # Ticket number & status
    draw.text((75, 215), 'TICKET NUMBER', fill='#6c757d', font=font_label)
    draw.text((75, 242), ticket.ticket_number, fill='#d94f4f', font=font_h)

    status_color = {'CONFIRMED': '#198754', 'COMPLETED': '#0d6efd', 'CANCELLED': '#dc3545'}.get(b.status, '#6c757d')
    draw.rounded_rectangle([W - 255, 218, W - 75, 270], radius=25, fill=status_color)
    draw.text((W - 165, 244), b.status, fill='#ffffff', font=font_sub, anchor='mm')

    draw.line([(75, 295), (W - 75, 295)], fill='#e9ecef', width=2)

    # Route box
    draw.rounded_rectangle([75, 320, W - 75, 430], radius=16, fill='#fdf3f3', outline='#f5c9c9', width=2)
    draw.text((110, 350), s.route.source, fill='#212529', font=font_h)
    draw.text((W // 2, 360), f'--->  {s.route.distance} km  --->', fill='#d94f4f', font=font_sub, anchor='mm')
    draw.text((W - 110, 350), s.route.destination, fill='#212529', font=font_h, anchor='ra')
    draw.text((110, 392), f'Departs: {s.departure_time.strftime("%H:%M")}', fill='#6c757d', font=font_small)
    draw.text((W // 2, 392), f'Duration: {s.route.estimated_duration}', fill='#6c757d', font=font_small, anchor='ma')
    draw.text((W - 110, 392), f'Arrives: {s.arrival_time.strftime("%H:%M")}', fill='#6c757d', font=font_small, anchor='ra')

    # Passenger & journey grid
    fields = [
        ('PASSENGER NAME', b.passenger_name, 'BOOKING ID', b.booking_id),
        ('PHONE NUMBER', b.passenger_phone, 'SEAT NUMBER', f'{b.seat_number:02d}'),
        ('TRAVEL DATE', str(b.travel_date), 'BUS / TYPE', f'{s.bus.bus_number} ({s.bus.bus_type})'),
        ('QUOTA / CONCESSION', b.get_concession_type_display(), 'LIVE STATUS', s.status_display_badge),
        ('PAYMENT ID', b.payment_id or 'N/A', 'BOOKED ON', b.booking_date.strftime('%d %b %Y')),
    ]
    y = 465
    for l1, v1, l2, v2 in fields:
        draw.text((75, y), l1, fill='#6c757d', font=font_label)
        draw.text((75, y + 24), str(v1), fill='#212529', font=font_val)
        draw.text((W // 2 + 25, y), l2, fill='#6c757d', font=font_label)
        draw.text((W // 2 + 25, y + 24), str(v2), fill='#212529', font=font_val)
        y += 74

    # Fare box
    draw.rounded_rectangle([75, y + 5, W - 75, y + 90], radius=14, fill='#f1f8f4', outline='#c3e6cb', width=2)
    base_display = b.base_fare if b.base_fare else b.amount
    draw.text((105, y + 25), f'Base Fare: Rs. {base_display}', fill='#495057', font=font_small)
    draw.text((105, y + 52), f'Discount: -Rs. {b.discount_amount}', fill='#198754', font=font_small)
    draw.text((W - 105, y + 48), f'TOTAL PAID: Rs. {b.amount}', fill='#198754', font=font_h, anchor='rm')
    y += 115

    # Route stops
    if stops:
        draw.text((75, y), 'ROUTE STOPS', fill='#6c757d', font=font_label)
        stops_text = '  >  '.join(stops)
        draw.text((75, y + 26), stops_text[:80], fill='#212529', font=font_small)
        y += 65

    # QR code
    qr_payload = (
        f'Ticket: {ticket.ticket_number} | Booking: {b.booking_id} | '
        f'Bus: {s.bus.bus_number} | Seat: {b.seat_number} | Status: {b.status}'
    )
    qr_img = qrcode.make(qr_payload).convert('RGB').resize((185, 185))
    qr_x = (W - 185) // 2
    img.paste(qr_img, (qr_x, y + 10))
    draw.text((W // 2, y + 210), 'Show this QR code to the conductor for verification', fill='#6c757d', font=font_small, anchor='mm')

    buf = BytesIO()
    img.save(buf, format='PDF', resolution=150.0)
    buf.seek(0)

    response = HttpResponse(buf.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{ticket.ticket_number}.pdf"'
    return response


@staff_member_required
def verify_ticket(request):
    """Conductor / Admin QR Ticket Verification page."""
    query = (request.GET.get('q') or request.POST.get('ticket_query') or '').strip()
    ticket = None
    not_found = False

    if request.method == 'POST' and request.POST.get('action') == 'mark_completed':
        t_id = request.POST.get('ticket_id')
        ticket = get_object_or_404(Ticket.objects.select_related('booking'), id=t_id)
        if ticket.booking.status == 'CONFIRMED':
            ticket.booking.status = 'COMPLETED'
            ticket.booking.save(update_fields=['status'])
            ticket.verified_at = timezone.now()
            ticket.verified_by = request.user
            ticket.save(update_fields=['verified_at', 'verified_by'])
            messages.success(request, f'Ticket {ticket.ticket_number} verified and marked as COMPLETED (Boarded)!')
        else:
            messages.warning(request, f'Ticket status is already {ticket.booking.status}.')
        query = ticket.ticket_number

    if query and not ticket:
        ticket = (
            Ticket.objects.select_related(
                'booking__schedule__bus', 'booking__schedule__route', 'booking__user', 'verified_by'
            )
            .filter(Q(ticket_number__iexact=query) | Q(booking__booking_id__iexact=query))
            .first()
        )
        if not ticket:
            not_found = True

    recent_verified = Ticket.objects.filter(verified_at__isnull=False).select_related(
        'booking__schedule__route', 'verified_by'
    ).order_by('-verified_at')[:8]

    return render(request, 'bookings/verify_ticket.html', {
        'query': query,
        'ticket': ticket,
        'not_found': not_found,
        'recent_verified': recent_verified,
    })


@login_required
def cancel_booking(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id, user=request.user)
    if request.method == 'POST':
        current_date = timezone.localdate()
        if booking.travel_date < current_date:
            messages.error(request, 'Cannot cancel past bookings.')
        elif booking.status == 'CANCELLED':
            messages.error(request, 'Booking is already cancelled.')
        elif booking.status == 'COMPLETED':
            messages.error(request, 'Cannot cancel a completed trip.')
        else:
            with transaction.atomic():
                booking.status = 'CANCELLED'
                booking.save(update_fields=['status'])
                schedule = Schedule.objects.select_for_update().get(id=booking.schedule_id)
                schedule.available_seats += 1
                schedule.save(update_fields=['available_seats'])
            messages.success(request, 'Booking cancelled successfully.')
    return redirect('my_bookings')
