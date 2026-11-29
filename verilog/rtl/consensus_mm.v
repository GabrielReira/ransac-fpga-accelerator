
`timescale 1ns/1ps

module consensus_mm (
    input wire clk,
    input wire reset,
    input wire [5:0] avs_address,
    input wire avs_read,
    input wire avs_write,
    input wire [31:0] avs_writedata,
    input wire [3:0] avs_byteenable,
    output reg [31:0] avs_readdata,
    output wire avs_waitrequest
);

    localparam [31:0] DEVICE_ID = 32'h5241_4E53;
    localparam [5:0] FIRST_CONFIG = 6'd4;
    localparam [5:0] LAST_CONFIG = 6'd13;

    // Pares: 32 bits inferiores. Impares: 16 bits superiores.
    reg [31:0] config_words [0:9];
    wire signed [47:0] coefficient_a;
    wire signed [47:0] coefficient_b;
    wire signed [47:0] coefficient_c;
    integer reset_index;
    reg [31:0] point_count_word;
    wire signed [47:0] configured_threshold;
    wire signed [47:0] configured_margin;
    wire [12:0] configured_point_count;

    // 15: uso da amostra; 16..18: indices da amostra;
    // 19: indice do ponto; 20..21: x; 22: y.
    reg [31:0] transfer_words [0:7];
    wire configured_use_samples;
    wire [11:0] configured_sample0, configured_sample1, configured_sample2;
    wire [11:0] staged_point_index;
    wire signed [47:0] staged_x;
    wire signed [15:0] staged_y;

    wire core_busy;
    wire core_done;
    wire core_uncertain;
    wire [31:0] core_inlier_count;
    wire core_read_inlier;
    wire core_is_inlier;
    wire core_point_valid;
    wire core_start;
    wire core_clear;

    // 23: indice da decisao. 24: bit 1 VALID, bit 0 INLIER.
    reg [31:0] decision_index_word;
    reg decision_ready;
    reg evaluation_pending;
    reg result_available;
    reg [12:0] evaluated_point_count;
    wire decision_index_write;
    wire decision_valid;

    assign decision_index_write = !reset && avs_write &&
                                  avs_address == 6'd23 &&
                                  (|avs_byteenable[1:0]);
    assign decision_valid = result_available && core_done && !core_busy &&
                            decision_ready &&
                            {1'b0, decision_index_word[11:0]} < evaluated_point_count;

    always @(posedge clk) begin
        if (reset) begin
            decision_index_word <= 32'd0;
            decision_ready <= 1'b0;
            evaluation_pending <= 1'b0;
            result_available <= 1'b0;
            evaluated_point_count <= 13'd0;
        end else begin
            if (decision_index_write)
                decision_index_word <=
                    merge_bytes(decision_index_word, avs_writedata, avs_byteenable) &
                    32'h0000_0FFF;

            // A RAM le o novo indice na subida seguinte a escrita.
            if (core_clear || core_start || core_point_valid || decision_index_write)
                decision_ready <= 1'b0;
            else
                decision_ready <= 1'b1;

            if (core_clear) begin
                evaluation_pending <= 1'b0;
                result_available <= 1'b0;
            end else if (core_start) begin
                evaluated_point_count <= configured_point_count;
                evaluation_pending <= 1'b1;
                result_available <= 1'b0;
            end else if (core_point_valid) begin
                evaluation_pending <= 1'b0;
                result_available <= 1'b0;
            end else if (evaluation_pending && core_done && !core_busy) begin
                evaluation_pending <= 1'b0;
                result_available <= 1'b1;
            end
        end
    end

    // Comandos: bit 0 START, bit 1 CLEAR, bit 2 LOAD_POINT.
    // Enviar no maximo um comando por escrita. Zero e uma operacao vazia.
    wire command_access;
    wire request_start, request_clear, request_load;
    wire sample_valid;
    wire configuration_valid;
    reg command_error;

    assign command_access = !reset && avs_write &&
                            avs_address == 6'd1 && avs_byteenable[0];
    assign request_start = command_access && avs_writedata[2:0] == 3'b001;
    assign request_clear = command_access && avs_writedata[2:0] == 3'b010;
    assign request_load = command_access && avs_writedata[2:0] == 3'b100;

    assign sample_valid = !configured_use_samples ||
                          (configured_point_count >= 13'd3 &&
                           {1'b0, configured_sample0} < configured_point_count &&
                           {1'b0, configured_sample1} < configured_point_count &&
                           {1'b0, configured_sample2} < configured_point_count &&
                           configured_sample0 != configured_sample1 &&
                           configured_sample0 != configured_sample2 &&
                           configured_sample1 != configured_sample2);
    assign configuration_valid = configured_point_count <= 13'd4096 &&
                                 configured_threshold > 48'sd0 &&
                                 configured_margin >= 48'sd0 &&
                                 sample_valid;

    assign core_start = request_start && !core_busy && configuration_valid;
    assign core_clear = reset || request_clear;
    assign core_point_valid = request_load && !core_busy;

    // Comando rejeitado preserva a execucao e registra o erro.
    // O proximo comando aceito, ou reset, limpa a indicacao.
    always @(posedge clk) begin
        if (reset)
            command_error <= 1'b0;
        else if (command_access) begin
            case (avs_writedata[2:0])
                3'b000: ;
                3'b001: command_error <= core_busy || !configuration_valid;
                3'b010: command_error <= 1'b0;
                3'b100: command_error <= core_busy;
                default: command_error <= 1'b1;
            endcase
        end
    end

    consensus_lab core (
        .clk(clk),
        .clear(core_clear),
        .a(coefficient_a),
        .b(coefficient_b),
        .c(coefficient_c),
        .threshold(configured_threshold),
        .uncertainty_margin(configured_margin),
        .x(staged_x),
        .y(staged_y),
        .point_valid(core_point_valid),
        .point_index(staged_point_index),
        .start(core_start),
        .point_count(configured_point_count),
        .use_samples(configured_use_samples),
        .sample0(configured_sample0),
        .sample1(configured_sample1),
        .sample2(configured_sample2),
        .busy(core_busy),
        .done(core_done),
        .uncertain(core_uncertain),
        .read_index(decision_index_word[11:0]),
        .read_inlier(core_read_inlier),
        .inlier_count(core_inlier_count),
        .is_inlier(core_is_inlier)
    );

    function [31:0] transfer_mask;
        input [5:0] address;
        begin
            case (address)
                6'd15: transfer_mask = 32'h0000_0001;
                6'd16, 6'd17, 6'd18, 6'd19:
                    transfer_mask = 32'h0000_0FFF;
                6'd20: transfer_mask = 32'hFFFF_FFFF;
                6'd21, 6'd22: transfer_mask = 32'h0000_FFFF;
                default: transfer_mask = 32'd0;
            endcase
        end
    endfunction

    function [31:0] merge_bytes;
        input [31:0] previous_value;
        input [31:0] incoming_value;
        input [3:0] enables;
        integer byte_index;
        begin
            merge_bytes = previous_value;
            for (byte_index = 0; byte_index < 4; byte_index = byte_index + 1)
                if (enables[byte_index])
                    merge_bytes[8 * byte_index +: 8] =
                        incoming_value[8 * byte_index +: 8];
        end
    endfunction

    assign coefficient_a = {config_words[1][15:0], config_words[0]};
    assign coefficient_b = {config_words[3][15:0], config_words[2]};
    assign coefficient_c = {config_words[5][15:0], config_words[4]};

    assign configured_threshold = {config_words[7][15:0], config_words[6]};
    assign configured_margin = {config_words[9][15:0], config_words[8]};
    assign configured_point_count = point_count_word[12:0];

    assign configured_use_samples = transfer_words[0][0];
    assign configured_sample0 = transfer_words[1][11:0];
    assign configured_sample1 = transfer_words[2][11:0];
    assign configured_sample2 = transfer_words[3][11:0];
    assign staged_point_index = transfer_words[4][11:0];
    assign staged_x = {transfer_words[6][15:0], transfer_words[5]};
    assign staged_y = transfer_words[7][15:0];

    assign avs_waitrequest = 1'b0;

    always @(posedge clk) begin
        if (reset) begin
            for (reset_index = 0; reset_index < 10; reset_index = reset_index + 1)
                config_words[reset_index] <= 32'd0;
            point_count_word <= 32'd0;
            for (reset_index = 0; reset_index < 8; reset_index = reset_index + 1)
                transfer_words[reset_index] <= 32'd0;
        end else if (avs_write) begin
            if (avs_address >= FIRST_CONFIG && avs_address <= LAST_CONFIG) begin
                config_words[avs_address - FIRST_CONFIG] <=
                    merge_bytes(config_words[avs_address - FIRST_CONFIG],
                                avs_writedata, avs_byteenable) &
                    (avs_address[0] ? 32'h0000_FFFF : 32'hFFFF_FFFF);
            end else if (avs_address == 6'd14) begin
                point_count_word <=
                    merge_bytes(point_count_word, avs_writedata, avs_byteenable) &
                    32'h0000_1FFF;
            end else if (avs_address >= 6'd15 && avs_address <= 6'd22) begin
                transfer_words[avs_address - 6'd15] <=
                    merge_bytes(transfer_words[avs_address - 6'd15],
                                avs_writedata, avs_byteenable) &
                    transfer_mask(avs_address);
            end
        end
    end

    always @* begin
        avs_readdata = 32'd0;
        if (!reset && avs_read) begin
            if (avs_address == 6'd0)
                avs_readdata = DEVICE_ID;
            else if (avs_address == 6'd2)
                avs_readdata = {28'd0, command_error, core_uncertain,
                               core_done, core_busy};
            else if (avs_address == 6'd3)
                avs_readdata = core_inlier_count;
            else if (avs_address >= FIRST_CONFIG &&
                     avs_address <= LAST_CONFIG)
                avs_readdata = config_words[avs_address - FIRST_CONFIG];
            else if (avs_address == 6'd14)
                avs_readdata = point_count_word;
            else if (avs_address >= 6'd15 && avs_address <= 6'd22)
                avs_readdata = transfer_words[avs_address - 6'd15];
            else if (avs_address == 6'd23)
                avs_readdata = decision_index_word;
            else if (avs_address == 6'd24 && decision_valid)
                avs_readdata = {30'd0, 1'b1, core_read_inlier};
        end
    end

endmodule
