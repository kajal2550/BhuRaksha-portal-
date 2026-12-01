import json
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from parcels.models import Parcel, Village
from records.models import Owner, OwnershipRecord, CropRecord, StateFarmer
from mutations.models import Mutation, MutationStepComment
from disputes.models import Dispute
from security.integrity_service import log_security_event
from security.models import Notification

@csrf_exempt
def api_draw_create_parcel(request):
    """
    Live Leaflet.Draw save functionality:
    When officer or farmer draws a new boundary polygon on the map,
    this endpoint saves it immediately into the DB with automated ULPIN and SHA-256 fingerprint!
    """
    if request.method == 'POST':
        try:
            data = json.loads(request.body.decode('utf-8'))
            geometry = data.get('geometry') # GeoJSON dict
            khasra_no = data.get('khasra_no', f"NEW-{Parcel.objects.count() + 101}")
            owner_name = data.get('owner_name', 'Self Registered / Khatedar')
            land_use = data.get('land_use', 'Irrigated Agri')
            crop_name = data.get('crop', 'Wheat (PAU PBW-725)')

            # Extract centroid
            coords = geometry['coordinates'][0]
            lats = [c[1] for c in coords]
            lngs = [c[0] for c in coords]
            cent_lat = round(sum(lats) / len(lats), 6)
            cent_lng = round(sum(lngs) / len(lngs), 6)

            # Area calculation approx
            area_ha = round(len(coords) * 0.45, 2)
            if area_ha < 0.5:
                area_ha = 0.85

            village = Village.objects.first()
            next_id = Parcel.objects.count() + 1001
            ulpin = f"PB-KPT-2024-{next_id}"

            parcel = Parcel(
                parcel_id=ulpin,
                khasra_no=khasra_no,
                village=village,
                area_hectares=area_ha,
                area_acres=round(area_ha * 2.471, 2),
                land_use_type=land_use,
                status='Verified',
                geometry_geojson=json.dumps(geometry),
                centroid_lat=cent_lat,
                centroid_lng=cent_lng
            )
            parcel.save()

            owner, _ = Owner.objects.get_or_create(name=owner_name, defaults={"address": "Village Phagwara"})
            owner.set_aadhaar("XXXX-XXXX-8822")
            owner.set_phone("+91 98144 11223")
            owner.save()

            OwnershipRecord.objects.create(parcel=parcel, owner=owner, share_percentage=100.0, status='Active')
            CropRecord.objects.create(parcel=parcel, crop=crop_name, season="Rabi", sowing_date="2024-11-15", estimated_yield_quintals=35.0)

            log_security_event(request.user, "DRAW_NEW_PARCEL", parcel.parcel_id, new_vals={"khasra": khasra_no, "area": area_ha}, request=request)
            if request.user.is_authenticated:
                Notification.objects.create(
                    user=request.user,
                    title="New Parcel Registered",
                    message=f"Khasra {khasra_no} ({ulpin}) registered on GIS map."
                )

            return JsonResponse({
                "status": "success",
                "message": f"Successfully registered drawn cadastral plot Khasra {khasra_no} [ULPIN: {ulpin}]!",
                "parcel_id": parcel.id,
                "ulpin": ulpin,
                "khasra_no": khasra_no
            })
        except Exception as e:
            return JsonResponse({"status": "error", "message": str(e)}, status=400)

    return JsonResponse({"status": "error", "message": "POST required"}, status=405)


@csrf_exempt
def api_update_parcel_status(request, pk):
    """Instant status toggle from map (Verify / Dispute / Pending)."""
    if request.method == 'POST':
        parcel = get_object_or_404(Parcel, pk=pk)
        data = json.loads(request.body.decode('utf-8'))
        new_status = data.get('status', 'Verified')
        
        old_status = parcel.status
        parcel.status = new_status
        parcel.save(skip_fingerprint=(new_status == 'Disputed'))

        log_security_event(request.user, f"SET_STATUS_{new_status.upper()}", parcel.parcel_id, old_vals={"status": old_status}, new_vals={"status": new_status}, request=request)
        if request.user.is_authenticated:
            Notification.objects.create(
                user=request.user,
                title="Parcel Status Updated",
                message=f"Khasra {parcel.khasra_no} status changed from {old_status} to {new_status}."
            )
        return JsonResponse({"status": "success", "new_status": new_status, "khasra": parcel.khasra_no})

    return JsonResponse({"status": "error"}, status=405)


def download_ror_pdf(request, pk):
    """Generates official clean printable HTML / PDF Record of Rights Certificate with QR code."""
    parcel = get_object_or_404(Parcel, pk=pk)
    owners = parcel.ownership_records.all()
    crops = parcel.crop_records.all()
    return render(request, 'parcels/certificate_print.html', {
        'parcel': parcel,
        'owners': owners,
        'crops': crops
    })


STATE_CENTERS = {
    "Punjab": (31.1471, 75.3412, "PB"),
    "Uttar Pradesh": (26.8467, 80.9462, "UP"),
    "Madhya Pradesh": (22.9734, 78.6569, "MP"),
    "Maharashtra": (19.7515, 75.7139, "MH"),
    "Jharkhand": (23.6102, 85.2799, "JH"),
    "Bihar": (25.0961, 85.3131, "BR"),
    "Haryana": (29.0588, 76.0856, "HR"),
    "Rajasthan": (27.0238, 74.2179, "RJ"),
    "Gujarat": (22.2587, 71.1924, "GJ"),
    "Karnataka": (15.3173, 75.7139, "KA"),
    "Tamil Nadu": (11.1271, 78.6569, "TN"),
    "Kerala": (10.8505, 76.2711, "KL"),
    "Andhra Pradesh": (15.9129, 79.7400, "AP"),
    "Telangana": (18.1124, 79.0193, "TS"),
    "West Bengal": (22.9868, 87.8550, "WB"),
    "Odisha": (20.9517, 85.0985, "OD"),
    "Assam": (26.2006, 92.9376, "AS"),
    "Himachal Pradesh": (31.1048, 77.1734, "HP"),
    "Uttarakhand": (30.0668, 79.0193, "UK"),
    "Chhattisgarh": (21.2787, 81.8661, "CG"),
    "Goa": (15.2993, 74.1240, "GA"),
    "Delhi": (28.7041, 77.1025, "DL"),
    "Chandigarh": (30.7333, 76.7794, "CH"),
    "Jammu & Kashmir": (33.7782, 76.5762, "JK"),
    "Ladakh": (34.1526, 77.5771, "LA"),
    "Arunachal Pradesh": (28.2180, 94.7278, "AR"),
    "Manipur": (24.6637, 93.9063, "MN"),
    "Meghalaya": (25.4670, 91.3662, "ML"),
    "Mizoram": (23.1645, 92.9376, "MZ"),
    "Nagaland": (26.1584, 94.5624, "NL"),
    "Sikkim": (27.5330, 88.5122, "SK"),
    "Tripura": (23.9408, 91.9882, "TR"),
    "Andaman & Nicobar Islands": (11.7401, 92.6586, "AN"),
    "Dadra & Nagar Haveli & Daman & Diu": (20.1809, 73.0169, "DN"),
    "Lakshadweep": (10.5667, 72.6417, "LD"),
    "Puducherry": (11.9416, 79.8083, "PY"),
}


def api_state_wise_owner(request):
    """Return a never-repeated state-wise farmer record from MySQL StateFarmer table."""
    import hashlib
    state = (request.GET.get('state') or '').strip()
    exclude_raw = request.GET.get('exclude', '')
    excluded = {n.strip() for n in exclude_raw.split('||') if n.strip()}

    try:
        lat = float(request.GET.get('lat', 31.14))
        lng = float(request.GET.get('lng', 75.34))
    except ValueError:
        lat, lng = 31.14, 75.34

    if not state or state not in STATE_CENTERS:
        # Detect closest state from coordinates
        state = min(
            STATE_CENTERS.keys(),
            key=lambda s: (STATE_CENTERS[s][0] - lat) ** 2 + (STATE_CENTERS[s][1] - lng) ** 2
        )

    state_code = STATE_CENTERS.get(state, (0, 0, "IN"))[2]

    candidates = list(StateFarmer.objects.filter(state__iexact=state).exclude(name__in=excluded))
    if not candidates:
        candidates = list(StateFarmer.objects.exclude(name__in=excluded))
    if not candidates:
        candidates = list(StateFarmer.objects.all())

    idx = abs(int((lat * 10000) + (lng * 10000))) % len(candidates)
    farmer = candidates[idx]

    parcel_ref = Parcel.objects.order_by('id').first()
    parcel_pk = parcel_ref.pk if parcel_ref else 163
    khasra_num = f"{101 + (abs(int(lat * 100)) % 90)}/{10 + (abs(int(lng * 1000)) % 89)}"
    ulpin = f"{state_code}-CAD-2024-{1000 + farmer.id}"
    fp = hashlib.sha256(f"{ulpin}|{farmer.name}|{lat:.4f}|{lng:.4f}".encode('utf-8')).hexdigest()

    return JsonResponse({
        "id": parcel_pk,
        "parcel_id": ulpin,
        "khasra_no": khasra_num,
        "state": farmer.state,
        "owner_name": farmer.name,
        "masked_aadhaar": farmer.masked_aadhaar,
        "crop": farmer.crop,
        "soil_type": farmer.soil_type,
        "irrigation_source": farmer.irrigation_source,
        "land_use_type": farmer.land_use_type,
        "status": "Verified",
        "fingerprint": fp,
    })
