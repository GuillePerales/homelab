// Bytes de red por aplicación (proceso, no hilo) para ebpf_exporter.
//
// Cuenta lo que cada proceso envía y recibe por TCP y UDP (v4 y v6) en la capa de sockets,
// es decir, bytes de datos de aplicación: sin cabeceras, sin retransmisiones y sin el tráfico
// que el kernel mueve por su cuenta (forwarding, ARP, ICMP). El tráfico por loopback se
// ignora cuando el socket está conectado.
//
// El nombre sale del hilo líder del proceso (group_leader), no del hilo que hace la llamada:
// un navegador o Steam tienen decenas de hilos con nombres propios.
#include <vmlinux.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include <bpf/bpf_core_read.h>

#define MAX_ENTRIES 1024

#define DIR_TX 1
#define DIR_RX 2
#define PROTO_TCP 1
#define PROTO_UDP 2

#define AF_INET 2
#define AF_INET6 10

struct key_t {
    char comm[16];
    u8 direction;
    u8 protocol;
}; // 18 bytes, sin relleno: tiene que sumar lo mismo que las etiquetas de app-network.yaml

struct {
    __uint(type, BPF_MAP_TYPE_LRU_HASH);
    __uint(max_entries, MAX_ENTRIES);
    __type(key, struct key_t);
    __type(value, u64);
} app_network_bytes_total SEC(".maps");

static __always_inline bool is_loopback(const struct sock *sk)
{
    u16 family = BPF_CORE_READ(sk, __sk_common.skc_family);

    if (family == AF_INET) {
        // Dirección en orden de red: el primer byte es el primero en memoria.
        u32 daddr = BPF_CORE_READ(sk, __sk_common.skc_daddr);
        return (daddr & 0xff) == 127;
    }

    if (family == AF_INET6) {
        struct in6_addr d = BPF_CORE_READ(sk, __sk_common.skc_v6_daddr);
        return d.in6_u.u6_addr32[0] == 0 && d.in6_u.u6_addr32[1] == 0 && d.in6_u.u6_addr32[2] == 0 &&
               d.in6_u.u6_addr32[3] == __builtin_bswap32(1);
    }

    return false;
}

static __always_inline int account(const struct sock *sk, long bytes, u8 direction, u8 protocol)
{
    if (bytes <= 0 || is_loopback(sk)) {
        return 0;
    }

    struct task_struct *task = (struct task_struct *)bpf_get_current_task_btf();
    struct key_t key = {};

    BPF_CORE_READ_STR_INTO(&key.comm, task, group_leader, comm);
    key.direction = direction;
    key.protocol = protocol;

    u64 *value = bpf_map_lookup_elem(&app_network_bytes_total, &key);
    if (value) {
        __sync_fetch_and_add(value, bytes);
    } else {
        u64 initial = bytes;
        bpf_map_update_elem(&app_network_bytes_total, &key, &initial, BPF_NOEXIST);
    }

    return 0;
}

// En los fexit solo se declara el primer argumento (sk) y el valor devuelto se pide al kernel:
// el número de parámetros cambia entre versiones (udp_recvmsg perdió addr_len) y el verificador
// rechaza el programa entero si la firma declarada no coincide.
static __always_inline long returned(unsigned long long *ctx)
{
    __u64 ret = 0;

    bpf_get_func_ret(ctx, &ret);
    return (int)ret; // las funciones devuelven int: un error es negativo
}

SEC("fexit/tcp_sendmsg")
int BPF_PROG(tcp_sendmsg_exit, struct sock *sk)
{
    return account(sk, returned(ctx), DIR_TX, PROTO_TCP);
}

// copied: bytes que la aplicación acaba de leer del socket
SEC("fentry/tcp_cleanup_rbuf")
int BPF_PROG(tcp_cleanup_rbuf_enter, struct sock *sk, int copied)
{
    return account(sk, copied, DIR_RX, PROTO_TCP);
}

SEC("fexit/udp_sendmsg")
int BPF_PROG(udp_sendmsg_exit, struct sock *sk)
{
    return account(sk, returned(ctx), DIR_TX, PROTO_UDP);
}

SEC("fexit/udpv6_sendmsg")
int BPF_PROG(udpv6_sendmsg_exit, struct sock *sk)
{
    return account(sk, returned(ctx), DIR_TX, PROTO_UDP);
}

SEC("fexit/udp_recvmsg")
int BPF_PROG(udp_recvmsg_exit, struct sock *sk)
{
    return account(sk, returned(ctx), DIR_RX, PROTO_UDP);
}

SEC("fexit/udpv6_recvmsg")
int BPF_PROG(udpv6_recvmsg_exit, struct sock *sk)
{
    return account(sk, returned(ctx), DIR_RX, PROTO_UDP);
}

char LICENSE[] SEC("license") = "GPL";
