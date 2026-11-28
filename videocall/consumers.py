import json

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.core.cache import cache

from api.models import Booking


# Development-only room counters.
ROOMS = {}


class CallConsumer(AsyncWebsocketConsumer):

    @database_sync_to_async
    def get_booking_participants(self, booking_id):
        return Booking.objects.filter(
            pk=booking_id,
            status__in=[
                Booking.STATUS.PENDING,
                Booking.STATUS.CONFIRMED,
            ]
        ).values(
            "customer_id",
            "technician_id"
        ).first()

    def call_key(self, booking_id):
        return f"videocall:booking:{booking_id}"

    async def send_json(self, data):
        await self.send(text_data=json.dumps(data))

    async def send_error(self, message):
        await self.send_json({
            "type": "call-error",
            "message": message
        })

    async def notify_user(self, user_id, payload):
        await self.channel_layer.group_send(
            f"notifications_{user_id}",
            {
                "type": "notification_event",
                "payload": payload
            }
        )

    async def notification_event(self, event):
        await self.send_json(event["payload"])

    async def connect(self):
        self.user = self.scope.get("user")
        self.joined = False
        self.mode = None

        if (
            not self.user
            or not self.user.is_authenticated
            or not self.user.is_active
        ):
            await self.close(code=4003)
            return

        room_name = self.scope["url_route"]["kwargs"].get(
            "room_name"
        )

        # Connection for incoming call notifications
        if room_name is None:
            self.mode = "notification"
            self.group_name = (
                f"notifications_{self.user.pk}"
            )

            await self.channel_layer.group_add(
                self.group_name,
                self.channel_name
            )

            self.joined = True
            await self.accept()

            await self.send_json({
                "type": "notification-connected"
            })
            return

        # Connection for WebRTC signaling
        self.mode = "call"

        if not room_name.startswith("booking_"):
            await self.close(code=4004)
            return

        booking_part = room_name.removeprefix("booking_")

        if not booking_part.isdigit():
            await self.close(code=4004)
            return

        self.booking_id = int(booking_part)

        participants = await self.get_booking_participants(
            self.booking_id
        )

        if not participants:
            await self.close(code=4003)
            return

        allowed_users = {
            participants["customer_id"],
            participants["technician_id"]
        }

        if self.user.pk not in allowed_users:
            await self.close(code=4003)
            return

        # Only enter the room after a call is accepted.
        call = await sync_to_async(cache.get)(
            self.call_key(self.booking_id)
        )

        if not call or call.get("status") != "accepted":
            await self.close(code=4003)
            return

        self.group_name = f"call_{room_name}"

        count = ROOMS.get(self.group_name, 0)

        if count >= 2:
            await self.close(code=4001)
            return

        await self.channel_layer.group_add(
            self.group_name,
            self.channel_name
        )

        ROOMS[self.group_name] = count + 1
        self.joined = True

        await self.accept()

        await self.send_json({
            "type": "joined",
            "count": ROOMS[self.group_name]
        })

        await self.channel_layer.group_send(
            self.group_name,
            {
                "type": "relay",
                "sender": self.channel_name,
                "payload": {
                    "type": "peer-joined"
                }
            }
        )

    async def disconnect(self, close_code):
        if not self.joined:
            return

        if self.mode == "call":
            ROOMS[self.group_name] = max(
                0,
                ROOMS.get(self.group_name, 1) - 1
            )

            if ROOMS[self.group_name] == 0:
                ROOMS.pop(self.group_name, None)

            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "relay",
                    "sender": self.channel_name,
                    "payload": {
                        "type": "peer-left"
                    }
                }
            )

        await self.channel_layer.group_discard(
            self.group_name,
            self.channel_name
        )

    async def receive(self, text_data=None, bytes_data=None):
        if text_data is None:
            return

        try:
            data = json.loads(text_data)
        except (json.JSONDecodeError, TypeError):
            await self.send_error("Invalid JSON")
            return

        if not isinstance(data, dict):
            return

        event_type = data.get("type")

        # Notification connection
        if self.mode == "notification":
            if event_type in (
                "call",
                "accept-call",
                "reject-call",
                "cancel-call"
            ):
                await self.handle_notification(data)
            return

        # Existing WebRTC signaling
        if self.mode == "call":
            if event_type not in (
                "offer",
                "answer",
                "ice-candidate"
            ):
                return

            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "relay",
                    "sender": self.channel_name,
                    "payload": data
                }
            )

    async def handle_notification(self, data):
        event_type = data.get("type")
        booking_id = data.get("booking_id")

        if (
            type(booking_id) is not int
            or booking_id <= 0
        ):
            await self.send_error("Invalid booking ID")
            return

        participants = await self.get_booking_participants(
            booking_id
        )

        if not participants:
            await self.send_error(
                "Booking not found or not eligible"
            )
            return

        customer_id = participants["customer_id"]
        technician_id = participants["technician_id"]

        if self.user.pk == customer_id:
            receiver_id = technician_id
        elif self.user.pk == technician_id:
            receiver_id = customer_id
        else:
            await self.send_error("Unauthorized booking")
            return

        if receiver_id is None:
            await self.send_error("Receiver unavailable")
            return

        key = self.call_key(booking_id)

        if event_type == "call":
            invitation = {
                "caller_id": self.user.pk,
                "receiver_id": receiver_id,
                "status": "pending"
            }

            created = await sync_to_async(cache.add)(
                key,
                invitation,
                timeout=90
            )

            if not created:
                await self.send_error(
                    "A call already exists for this booking"
                )
                return

            await self.notify_user(receiver_id, {
                "type": "incoming-call",
                "booking_id": booking_id,
                "caller_id": self.user.pk
            })

            await self.send_json({
                "type": "call-sent",
                "booking_id": booking_id
            })
            return

        call = await sync_to_async(cache.get)(key)

        if not call:
            await self.send_error("Call expired or not found")
            return

        if event_type == "accept-call":
            if (
                self.user.pk != call["receiver_id"]
                or call["status"] != "pending"
            ):
                await self.send_error(
                    "Cannot accept this call"
                )
                return

            call["status"] = "accepted"

            await sync_to_async(cache.set)(
                key,
                call,
                timeout=7200
            )

            payload = {
                "type": "call-accepted",
                "booking_id": booking_id,
                "room_name": f"booking_{booking_id}"
            }

            await self.notify_user(
                call["caller_id"],
                payload
            )

            await self.send_json(payload)
            return

        if event_type == "reject-call":
            if (
                self.user.pk != call["receiver_id"]
                or call["status"] != "pending"
            ):
                await self.send_error(
                    "Cannot reject this call"
                )
                return

            await sync_to_async(cache.delete)(key)

            await self.notify_user(
                call["caller_id"],
                {
                    "type": "call-rejected",
                    "booking_id": booking_id
                }
            )
            return

        if event_type == "cancel-call":
            if (
                self.user.pk != call["caller_id"]
                or call["status"] != "pending"
            ):
                await self.send_error(
                    "Cannot cancel this call"
                )
                return

            await sync_to_async(cache.delete)(key)

            await self.notify_user(
                call["receiver_id"],
                {
                    "type": "call-cancelled",
                    "booking_id": booking_id
                }
            )
            return

    async def relay(self, event):
        if event["sender"] == self.channel_name:
            return

        await self.send_json(event["payload"])